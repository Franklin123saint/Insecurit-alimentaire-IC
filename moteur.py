# -*- coding: utf-8 -*-
"""Moteur de règles + construction de l'ontologie (OWL) - vulnérabilité alimentaire, Dschang.
Usage : python moteur.py          -> évalue les ménages, produit ontologie_dschang.owl et rapport_evaluations.md
Les règles et seuils sont lus dans regles.json (BNF3) ; les ménages dans donnees_menages_test.json."""
import sys, json, types, datetime, shutil, unicodedata
from pathlib import Path
from owlready2 import (get_ontology, Thing, ObjectProperty, DataProperty, FunctionalProperty,
                       AllDisjoint, World, sync_reasoner_hermit, OwlReadyInconsistentOntologyError)

BASE = Path(__file__).parent
IRI = "http://www.univ-dschang.cm/ontologies/vulnerabilite-alimentaire#"
CAT = {"économique": "economique", "agricole": "agricole", "élevage": "elevage", "sanitaire": "sanitaire", "choc": "choc"}
NIV_ID = {1: "Faible", 2: "Moyen", 3: "Eleve", 4: "Critique"}

def cle_quartier(nom):
    """Identifiant d'un quartier : sans accent, sans majuscule, espaces remplacés (Foréké et Foreke → foreke)."""
    t = unicodedata.normalize("NFD", nom.strip()).encode("ascii", "ignore").decode().lower()
    return "_".join(t.split())

# ----------------------------------------------------------------- moteur de règles
def classer(valeur, bandes):
    for b in bandes:
        if b["max"] is None or valeur <= b["max"]:
            return b["classe"]

def classer_hfias(freqs, spec):
    """Catégorie HFIAS (FANTA) à partir des 9 fréquences (0 à 3) ; retourne (classe, motif)."""
    if len(freqs) != 9 or any(f not in (0, 1, 2, 3) for f in freqs):
        raise ValueError("hfias_reponses : 9 valeurs entre 0 et 3 attendues")
    for r in spec["regles"]:
        for q, fmin in r["si_une_de"]:
            if freqs[q - 1] >= fmin:
                return r["classe"], f"Q{q} ≥ {fmin}"
    return spec["classe_par_defaut"], "aucune condition d'insécurité remplie"

def evaluer(m, R):
    """Applique R1 à R9 à un ménage ; retourne les résultats et la trace (justification)."""
    niv = R["niveaux"]; trace = []
    # calcul du rCSI à partir des jours (pondération)
    rcsi = sum(m["strategies"][k] * R["strategies_rcsi"][k]["poids"] for k in m["strategies"])
    if "hfias_reponses" not in m:
        raise KeyError("hfias_reponses (9 fréquences de 0 à 3) est requis : la catégorie HFIAS se calcule à partir des réponses, pas du score")
    hfias_score = sum(m["hfias_reponses"])
    valeurs = {"SCA": m["sca"], "HFIAS": hfias_score, "rCSI": rcsi}
    # R1
    facteurs = [dict(f, regle=None) for f in m["facteurs"]]
    part = m["revenu"]["dep_alim"] / m["revenu"]["dep_tot"]
    if part >= R["R1"]["seuil_part_alimentaire"]:
        facteurs.append({"categorie": R["R1"]["categorie"], "degre": R["R1"]["degre"], "choc": False, "regle": "R1",
                         "description": f"Part des dépenses alimentaires {part:.0%} ≥ {R['R1']['seuil_part_alimentaire']:.0%}"})
        trace.append(("R1", f"part des dépenses alimentaires = {part:.0%} ≥ {R['R1']['seuil_part_alimentaire']:.0%} → facteur économique"))
    # R2-R4
    cl = {}
    for ind, cle, r in (("SCA", "R2_SCA", "R2"), ("HFIAS", "R3_HFIAS", "R3"), ("rCSI", "R4_RCSI", "R4")):
        if ind == "HFIAS":
            cl[ind], motif = classer_hfias(m["hfias_reponses"], R["classification"][cle])
            trace.append((r, f"HFIAS : score {valeurs[ind]:g}, catégorie FANTA {cl[ind]} ({motif}) → classe {cl[ind]}"))
        else:
            cl[ind] = classer(valeurs[ind], R["classification"][cle]["bandes"])
            trace.append((r, f"{ind} = {valeurs[ind]:g} → classe {cl[ind]}"))
    # R5 : moyenne arrondie (0,5 vers le haut) en arithmétique entière : (2s+3)//6
    s = sum(cl.values()); niveau = (2 * s + 3) // 6
    trace.append(("R5", f"moyenne des classes = {s}/3 = {s/3:.2f} → niveau de base {niveau} ({niv[str(niveau)]})"))
    # R6
    if cl["SCA"] == R["R6"]["classe_critique"] and (cl["HFIAS"] == 4 or valeurs["rCSI"] >= R["R6"]["rcsi_min"]):
        niveau = 4
        trace.append(("R6", "SCA pauvre et (HFIAS sévère ou rCSI ≥ 19) → niveau critique"))
    # R7
    nb_eleves = sum(1 for f in facteurs if f["degre"] >= R["R7"]["degre_min"])
    if niveau < 4 and nb_eleves >= R["R7"]["nb_min_facteurs"]:
        niveau += 1
        trace.append(("R7", f"{nb_eleves} facteurs de degré élevé et niveau non critique → niveau relevé d'un cran ({niv[str(niveau)]})"))
    # R8
    recs = [("niveau", str(niveau), R["recommandations_niveau"][str(niveau)])]
    for cat in sorted({f["categorie"] for f in facteurs}):
        recs.append(("facteur", cat, R["recommandations_facteur"][cat]))
    trace.append(("R8", "recommandations : " + ", ".join(r[2]["intitule"] for r in recs)))
    # R9
    justif = (f"Ménage {m['id']} : niveau {niv[str(niveau)]}. Mesures : " +
              ", ".join(f"{k}={valeurs[k]:g} (classe {cl[k]})" for k in valeurs) +
              ". Facteurs : " + (", ".join(f"{f['categorie']} (degré {f['degre']})" for f in facteurs) or "aucun") +
              ". Règles déclenchées : " + ", ".join(sorted({t[0] for t in trace} | {"R9"})) + ".")
    trace.append(("R9", "justification enregistrée"))
    return {"valeurs": valeurs, "classes": cl, "niveau": niveau, "facteurs": facteurs, "recs": recs,
            "trace": trace, "justification": justif, "part": part}

# ----------------------------------------------------------------- ontologie
def construire(R, donnees):
    onto = get_ontology(IRI)
    with onto:
        class Menage(Thing): pass
        class Individu(Thing): pass
        class Quartier(Thing): pass
        class CaracteristiqueSocioeconomique(Thing): pass
        class Ressource(Thing): pass
        class RessourceEconomique(Ressource): pass
        class RessourceAlimentaire(Ressource): pass
        class FacteurVulnerabilite(Thing): pass
        class Choc(FacteurVulnerabilite): pass
        class StrategieAdaptation(Thing): pass
        class AdoptionStrategie(Thing): pass   # relation qualifiée adopte (porte nbJours)
        class Assistance(Thing): pass
        class IndicateurAlimentaire(Thing): pass
        class MesureIndicateur(Thing): pass
        class Evaluation(Thing): pass
        class Regle(Thing): pass
        class NiveauVulnerabilite(Thing): pass
        class Recommandation(Thing): pass
        AllDisjoint([Menage, Individu, Quartier, CaracteristiqueSocioeconomique, Ressource, FacteurVulnerabilite,
                     StrategieAdaptation, AdoptionStrategie, Assistance, IndicateurAlimentaire, MesureIndicateur,
                     Evaluation, Regle, NiveauVulnerabilite, Recommandation])
        AllDisjoint([RessourceEconomique, RessourceAlimentaire])
    labels = {Menage: "Ménage", Individu: "Individu", Quartier: "Quartier",
              CaracteristiqueSocioeconomique: "CaractéristiqueSocioéconomique", Ressource: "Ressource",
              RessourceEconomique: "RessourceÉconomique", RessourceAlimentaire: "RessourceAlimentaire",
              FacteurVulnerabilite: "FacteurVulnérabilité", Choc: "Choc", StrategieAdaptation: "StratégieAdaptation",
              AdoptionStrategie: "AdoptionStratégie", Assistance: "Assistance", IndicateurAlimentaire: "IndicateurAlimentaire",
              MesureIndicateur: "MesureIndicateur", Evaluation: "Évaluation", Regle: "Règle",
              NiveauVulnerabilite: "NiveauVulnérabilité", Recommandation: "Recommandation"}
    for c, l in labels.items(): c.label = [l]

    def op(name, dom, rng, label):
        with onto:
            p = types.new_class(name, (ObjectProperty,)); p.domain = [dom]; p.range = [rng]; p.label = [label]
        return p
    def dp(name, dom, rng):
        with onto:
            p = types.new_class(name, (DataProperty, FunctionalProperty)); p.domain = [dom]; p.range = [rng]
        return p
    resideDans = op("resideDans", Menage, Quartier, "réside dans")
    estComposeDe = op("estComposeDe", Menage, Individu, "est composé de")
    possede = op("possede", Menage, CaracteristiqueSocioeconomique, "possède")
    disposeDe = op("disposeDe", Menage, Ressource, "dispose de")
    estExposeA = op("estExposeA", Menage, FacteurVulnerabilite, "est exposé à")
    adopte = op("adopte", Menage, AdoptionStrategie, "adopte")
    deStrategie = op("deStrategie", AdoptionStrategie, StrategieAdaptation, "de la stratégie")
    aRecu = op("aRecu", Menage, Assistance, "a reçu")
    concerne = op("concerne", Evaluation, Menage, "concerne")
    comprend = op("comprend", Evaluation, MesureIndicateur, "comprend")
    porteSur = op("porteSur", MesureIndicateur, IndicateurAlimentaire, "porte sur")
    prendEnCompte = op("prendEnCompte", Evaluation, FacteurVulnerabilite, "prend en compte")
    applique = op("applique", Evaluation, Regle, "applique")
    determine = op("determine", Evaluation, NiveauVulnerabilite, "détermine")
    propose = op("propose", Evaluation, Recommandation, "propose")
    estAdapteeA = op("estAdapteeA", Recommandation, NiveauVulnerabilite, "est adaptée à")
    cible = op("cible", Recommandation, FacteurVulnerabilite, "cible")
    P = {}
    spec = [("identifiant", Thing, str), ("tailleMenage", Menage, int), ("nbEnfantsMoins5", Menage, int),
            ("diversiteAlimentaire", Menage, int), ("age", Individu, int), ("sexe", Individu, str),
            ("niveauInstruction", Individu, str), ("activite", Individu, str), ("estChefDeMenage", Individu, bool), ("statutChef", Menage, str),
            ("nomQuartier", Quartier, str), ("sourcesRevenus", CaracteristiqueSocioeconomique, str),
            ("niveauRevenu", CaracteristiqueSocioeconomique, float), ("depensesAlimentaires", CaracteristiqueSocioeconomique, float),
            ("depensesTotales", CaracteristiqueSocioeconomique, float), ("partDepensesAlimentaires", CaracteristiqueSocioeconomique, float),
            ("typeRessource", Ressource, str), ("disponibilite", Ressource, str),
            ("categorie", FacteurVulnerabilite, str), ("description", Thing, str), ("degreInfluence", FacteurVulnerabilite, int),
            ("intitule", Thing, str), ("poidsRCSI", StrategieAdaptation, int), ("nbJours", AdoptionStrategie, int),
            ("typeAssistance", Assistance, str), ("sourceAssistance", Assistance, str), ("dateAssistance", Assistance, datetime.datetime),
            ("nom", IndicateurAlimentaire, str), ("periodeRappel", IndicateurAlimentaire, str), ("seuils", IndicateurAlimentaire, str),
            ("valeur", MesureIndicateur, float), ("classe", MesureIndicateur, int), ("dateMesure", MesureIndicateur, datetime.datetime),
            ("dateEvaluation", Evaluation, datetime.datetime), ("methode", Evaluation, str), ("justification", Evaluation, str),
            ("enonce", Regle, str), ("source", Regle, str), ("libelle", NiveauVulnerabilite, str), ("rang", NiveauVulnerabilite, int),
            ("typeIntervention", Recommandation, str), ("structureCompetente", Recommandation, str)]
    for n, d, r in spec: P[n] = dp(n, d, r)

    date = datetime.datetime.fromisoformat(donnees["date"])
    with onto:
        # niveaux
        N = {}
        for k, lib in R["niveaux"].items():
            n = NiveauVulnerabilite(NIV_ID[int(k)]); n.label = [lib]; n.libelle = lib; n.rang = int(k); N[int(k)] = n
        # indicateurs
        I = {}
        for nom, rappel, seuils in (("SCA", "7 jours", "21 / 35 (PAM)"), ("HFIAS", "4 semaines", "catégories FANTA (réponses aux 9 questions)"), ("rCSI", "7 jours", "3 / 9 / 19")):
            i = IndicateurAlimentaire("Ind_" + nom); i.nom = nom; i.periodeRappel = rappel; i.seuils = seuils; I[nom] = i
        # stratégies
        S = {}
        for k, v in R["strategies_rcsi"].items():
            s = StrategieAdaptation("Strat_" + k); s.intitule = v["intitule"]; s.poidsRCSI = v["poids"]; S[k] = s
        # règles
        enonces = {"R1": "Part des dépenses alimentaires ≥ 65 % → facteur économique",
                   "R2": "Classification du SCA", "R3": "Classification du HFIAS", "R4": "Classification du rCSI",
                   "R5": "Niveau de base = moyenne des classes arrondie", "R6": "SCA pauvre et (HFIAS sévère ou rCSI ≥ 19) → critique",
                   "R7": "≥ 3 facteurs de degré élevé et non critique → niveau relevé d'un cran",
                   "R8": "Niveau et facteur → recommandation associée", "R9": "Traçabilité de l'évaluation"}
        G = {}
        for k, e in enonces.items():
            g = Regle(k); g.identifiant = k; g.enonce = e; g.source = "Chapitre 3, section 3.3.3"; G[k] = g
        # facteurs génériques et recommandations
        FG = {}
        for cat, cid in CAT.items():
            f = (Choc if cat == "choc" else FacteurVulnerabilite)("FacteurType_" + cid)
            f.categorie = cat; f.description = "Type de facteur : " + cat; FG[cat] = f
        REC = {}
        for k, v in R["recommandations_niveau"].items():
            r = Recommandation("Rec_niveau_" + NIV_ID[int(k)]); r.intitule = v["intitule"]; r.description = v["description"]
            r.typeIntervention = v["type"]; r.structureCompetente = v["structure"]; r.estAdapteeA = [N[int(k)]]; REC[("niveau", k)] = r
        for cat, v in R["recommandations_facteur"].items():
            r = Recommandation("Rec_facteur_" + CAT[cat]); r.intitule = v["intitule"]; r.description = v["description"]
            r.typeIntervention = v["type"]; r.structureCompetente = v["structure"]; r.cible = [FG[cat]]; REC[("facteur", cat)] = r
        # ménages
        Q = {}; resultats = {}
        for m in donnees["menages"]:
            mid = m["id"]
            ck = cle_quartier(m["quartier"])
            if ck not in Q:
                q = Quartier("Quartier_" + ck); q.nomQuartier = m["quartier"]; q.label = [m["quartier"]]; Q[ck] = q
            res = evaluer(m, R); resultats[mid] = res
            me = Menage(mid); me.identifiant = mid; me.resideDans = [Q[ck]]
            me.tailleMenage = len(m["individus"]); me.nbEnfantsMoins5 = sum(1 for x in m["individus"] if x["age"] < 5)
            me.statutChef = {"déduit": "deduit", "présumé": "presume", "non identifié": "non_identifie"}.get(m.get("statut_chef", "saisi"), "saisi")
            if m.get("diversite") is not None: me.diversiteAlimentaire = m["diversite"]
            for j, x in enumerate(m["individus"], 1):
                ind = Individu(f"{mid}_I{j}"); ind.age = x["age"]; ind.sexe = x["sexe"]; ind.niveauInstruction = x.get("instruction", "non renseigné")
                ind.activite = x.get("activite", "non renseigné"); ind.estChefDeMenage = x["chef"]; me.estComposeDe.append(ind)
            rv = m["revenu"]; c = CaracteristiqueSocioeconomique(f"{mid}_CSE"); c.sourcesRevenus = rv["sources"]
            c.niveauRevenu = float(rv["niveau"]); c.depensesAlimentaires = float(rv["dep_alim"]); c.depensesTotales = float(rv["dep_tot"])
            c.partDepensesAlimentaires = round(res["part"], 4); me.possede = [c]
            for j, x in enumerate(m["ressources"], 1):
                r = (RessourceEconomique if x["classe"] == "RessourceEconomique" else RessourceAlimentaire)(f"{mid}_Res{j}")
                r.typeRessource = x["type"]; r.disponibilite = x.get("disponibilite", "non renseigné"); me.disposeDe.append(r)
            for k, jours in m["strategies"].items():
                if jours > 0:
                    a = AdoptionStrategie(f"{mid}_Adopt_{k}"); a.nbJours = jours; a.deStrategie = [S[k]]; me.adopte.append(a)
            for j, x in enumerate(m["assistance"], 1):
                a = Assistance(f"{mid}_Aide{j}"); a.typeAssistance = x["type"]; a.sourceAssistance = x["source"]
                a.dateAssistance = datetime.datetime.fromisoformat(x["date"]); me.aRecu.append(a)
            # facteurs du ménage
            fact_ind = []
            for j, f in enumerate(res["facteurs"], 1):
                fi = (Choc if f["categorie"] == "choc" or f.get("choc") else FacteurVulnerabilite)(f"{mid}_Fact{j}")
                fi.categorie = f["categorie"]; fi.description = f["description"]; fi.degreInfluence = f["degre"]; fact_ind.append(fi)
            me.estExposeA = fact_ind
            # évaluation
            ev = Evaluation(f"Eval_{mid}"); ev.dateEvaluation = date; ev.methode = "Règles R1-R9 (regles.json)"
            ev.justification = res["justification"]; ev.concerne = [me]
            for ind in ("SCA", "HFIAS", "rCSI"):
                me_ = MesureIndicateur(f"{mid}_Mes_{ind}"); me_.valeur = float(res["valeurs"][ind]); me_.classe = res["classes"][ind]
                me_.dateMesure = date; me_.porteSur = [I[ind]]; ev.comprend.append(me_)
            ev.prendEnCompte = fact_ind
            ev.applique = [G[k] for k in sorted({t[0] for t in res["trace"]})]
            ev.determine = [N[res["niveau"]]]
            ev.propose = [REC[(t, k)] for t, k, _ in res["recs"]]
    return onto, resultats

def verifier_coherence(chemin):
    """BNF1 : test de cohérence avec le raisonneur HermiT (nécessite Java)."""
    if not shutil.which("java"): return "non exécuté (Java absent)"
    w = World(); w.get_ontology("file://" + str(chemin)).load()
    try:
        with w.get_ontology("file://" + str(chemin)):
            sync_reasoner_hermit(w, infer_property_values=False)
        return "cohérente (HermiT)"
    except OwlReadyInconsistentOntologyError:
        return "INCOHÉRENTE"
    except Exception as e:
        return f"non concluant ({type(e).__name__})"

ATTENDU = {"M01": 1, "M02": 3, "M03": 4, "M04": 3}

def main():
    """python moteur.py          : 4 ménages fictifs -> ontologie_dschang.owl, rapport_evaluations.md
    python moteur.py --kobo   : fictifs + réels (donnees_menages_kobo.json) -> ontologie_dschang_complete.owl"""
    complet = "--kobo" in sys.argv
    R = json.loads((BASE / "regles.json").read_text(encoding="utf-8"))
    D = json.loads((BASE / "donnees_menages_test.json").read_text(encoding="utf-8"))
    if complet:
        K = json.loads((BASE / "donnees_menages_kobo.json").read_text(encoding="utf-8"))
        D = dict(D, menages=D["menages"] + K["menages"])
    onto, res = construire(R, D)
    chemin = BASE / ("ontologie_dschang_complete.owl" if complet else "ontologie_dschang.owl"); onto.save(file=str(chemin), format="rdfxml")
    out = [f"# Rapport d'évaluations{' (jeux A et B)' if complet else ''} (généré par moteur.py)\n"]
    for mid, r in res.items():
        att = ATTENDU.get(mid)
        suite = "" if att is None else f" (attendu : {R['niveaux'][str(att)]}) {'OK' if r['niveau'] == att else 'ÉCART'}"
        out.append(f"## {mid} → {R['niveaux'][str(r['niveau'])]}{suite}\n")
        out += [f"- **{reg}** : {txt}" for reg, txt in r["trace"]]; out.append("")
    coh = verifier_coherence(chemin)
    out.append(f"## Test de cohérence (BNF1)\n\n{coh}\n")
    (BASE / ("rapport_evaluations_complet.md" if complet else "rapport_evaluations.md")).write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))

if __name__ == "__main__":
    main()
