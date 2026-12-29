import json
from pathlib import Path
import pandas as pd
import streamlit as st
from moteur import evaluer

st.set_page_config(
    page_title="Observatoire Alimentaire · Dschang",
    layout="wide",
)

BASE = Path(__file__).parent
F_REGLES = BASE / "regles.json"
F_DONNEES = BASE / "donnees_menages_test.json"
F_SPARQL = BASE / "requetes.sparql"
F_KOBO = BASE / "donnees_menages_kobo.json"

NOMS = {
    "SCA": "Consommation alimentaire",
    "HFIAS": "Accès à la nourriture",
    "rCSI": "Stratégies d'adaptation",
}
SEUILS_MAX = {"SCA": 112.0, "HFIAS": 27.0, "rCSI": 56.0}
LIB = {
    "SCA": {1: "Acceptable", 2: "À surveiller", 3: "Limite", 4: "Pauvre"},
    "HFIAS": {1: "Sécurité", 2: "Insécurité légère", 3: "Insécurité modérée", 4: "Insécurité sévère"},
    "rCSI": {1: "Faible", 2: "Modéré", 3: "Fréquent", 4: "Extrême"},
}


def sauver_donnees():
    F_DONNEES.write_text(
        json.dumps(st.session_state.data, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


if "data" not in st.session_state:
    st.session_state.data = json.loads(F_DONNEES.read_text(encoding="utf-8"))

R = json.loads(F_REGLES.read_text(encoding="utf-8"))
NIV = {int(k): v for k, v in R["niveaux"].items()}


def reels():
    """Ménages réels de l'enquête pilote (lecture seule), produits par charger_kobo.py."""
    return json.loads(F_KOBO.read_text(encoding="utf-8"))["menages"] if F_KOBO.exists() else []


def tous():
    return st.session_state.data["menages"] + reels()


def tout_evaluer():
    return {m["id"]: evaluer(m, R) for m in tous()}


def render_header(title, subtitle, action_label=None, target_page=None):
    col_t, col_a = st.columns((4, 1))
    with col_t:
        st.title(title, anchor=False)
        st.caption(subtitle)
    with col_a:
        if action_label and target_page:
            st.write("")
            if st.button(action_label, icon=":material/add:", type="primary", width="stretch"):
                st.switch_page(target_page)
    st.divider()


def render_diagnostic_card(menage, res):
    niveau = res["niveau"]
    label_niveau = NIV[niveau]

    top_l, top_r = st.columns((3, 1))
    with top_l:
        st.subheader(f"Ménage {menage['id']}", anchor=False)
        st.caption(
            f"Quartier : **{menage.get('quartier', 'Non précisé')}** · "
            f"Taille : **{menage.get('taille') or len(menage.get('individus', [])) or '—'} pers.**"
        )
        if menage.get("source") == "kobo":
            st.caption(f"Ménage réel (enquête pilote, lecture seule) · chef de ménage : **{menage['statut_chef']}** "
                       f"({menage['explication_chef']})")
    with top_r:
        if niveau == 4:
            st.error(f"Niveau {niveau} · {label_niveau}")
        elif niveau == 3:
            st.warning(f"Niveau {niveau} · {label_niveau}")
        elif niveau == 2:
            st.info(f"Niveau {niveau} · {label_niveau}")
        else:
            st.success(f"Niveau {niveau} · {label_niveau}")

    c1, c2, c3 = st.columns(3)
    for col, k in zip((c1, c2, c3), ("SCA", "HFIAS", "rCSI")):
        val = float(res["valeurs"][k])
        classe = res["classes"][k]
        with col:
            with st.container(border=True):
                st.caption(f"{NOMS[k]} ({k})")
                st.metric(
                    label=k,
                    value=f"{val:g}",
                    delta=LIB[k].get(classe, f"Classe {classe}"),
                    delta_color="off",
                    label_visibility="collapsed",
                )
                ratio = min(max(val / SEUILS_MAX[k], 0.0), 1.0)
                st.progress(ratio)

    tab_actions, tab_facteurs, tab_trace = st.tabs((
        f"Actions recommandées ({len(res['recs'])})",
        f"Facteurs de risque ({len(res['facteurs'])})",
        "Justification du calcul",
    ))

    with tab_actions:
        if not res["recs"]:
            st.success("Aucune intervention urgente requise pour ce profil.")
        else:
            for r in res["recs"]:
                with st.container(border=True):
                    st.markdown(f"**{r[2]['intitule']}** · *{r[2]['structure']}*")
                    st.write(r[2]["description"])

    with tab_facteurs:
        if not res["facteurs"]:
            st.info("Aucun facteur aggravant détecté.")
        else:
            df_f = pd.DataFrame([
                {
                    "Catégorie": f["categorie"].capitalize(),
                    "Observation": f["description"],
                    "Gravité": f"{f['degre']}/3",
                }
                for f in res["facteurs"]
            ])
            st.dataframe(df_f, hide_index=True, width="stretch")

    with tab_trace:
        for rule_id, desc in res["trace"]:
            st.markdown(f"- **`{rule_id}`** : {desc}")


def page_accueil():
    render_header(
        "Observatoire de Vulnérabilité · Dschang",
        "Pilotage et priorisation des interventions d'aide alimentaire",
        action_label="Nouveau diagnostic",
        target_page=pg_nouveau,
    )

    menages = tous()
    res = tout_evaluer()

    if not menages:
        st.info("Aucun ménage enregistré. Cliquez sur **Nouveau diagnostic** pour démarrer.")
        return

    kpi_cols = st.columns(5)
    with kpi_cols[0]:
        with st.container(border=True):
            st.metric("Total évalués", len(menages))
    for k, col in zip(sorted(NIV, reverse=True), kpi_cols[1:]):
        count = sum(1 for r in res.values() if r["niveau"] == k)
        pct = round((count / len(menages)) * 100)
        with col:
            with st.container(border=True):
                st.metric(NIV[k], count, delta=f"{pct}% du total", delta_color="off")

    st.write("")

    col_chart, col_table = st.columns((2, 3))

    with col_chart:
        with st.container(border=True):
            st.subheader("Répartition par niveau", anchor=False)
            st.caption("Vue d'ensemble des ménages selon leur urgence")
            chart_data = pd.DataFrame({
                "Niveau": [NIV[k] for k in sorted(NIV)],
                "Ménages": [sum(1 for r in res.values() if r["niveau"] == k) for k in sorted(NIV)],
            })
            st.bar_chart(chart_data, x="Niveau", y="Ménages", color="#0F5E73", height=280)

    with col_table:
        with st.container(border=True):
            st.subheader("Derniers diagnostics", anchor=False)
            st.caption("Aperçu rapide de tous les ménages évalués")
            df_summary = pd.DataFrame([
                {
                    "ID": m["id"],
                    "Source": "réel" if m.get("source") == "kobo" else "fictif",
                    "Quartier": m.get("quartier", "—"),
                    "Statut": NIV[res[m["id"]]["niveau"]],
                    "SCA": res[m["id"]]["valeurs"]["SCA"],
                    "HFIAS": res[m["id"]]["valeurs"]["HFIAS"],
                    "rCSI": res[m["id"]]["valeurs"]["rCSI"],
                }
                for m in menages
            ])
            st.dataframe(df_summary, hide_index=True, width="stretch", height=280)


def page_nouveau():
    render_header(
        "Nouveau diagnostic ménage",
        "Renseignez les indicateurs terrain pour calculer le niveau de priorité",
    )

    with st.form("form_ux_menage"):
        tab1, tab2 = st.tabs(("1. Identification du ménage", "2. Indicateurs alimentaires"))

        with tab1:
            c1, c2, c3 = st.columns(3)
            m_id = c1.text_input("Code ménage", value=f"M-{len(st.session_state.data['menages']) + 1:03d}")
            quartier = c2.selectbox(
                "Groupement / Quartier (Dschang)",
                ("Foréké-Dschang", "Foto", "Fongo-Tongo", "Fossong-Wentcheng", "Autre"),
            )
            taille = c3.number_input("Membres du foyer", min_value=1, max_value=30, value=5)

        with tab2:
            st.markdown("**Consommation alimentaire (SCA)** : nombre de jours (0 à 7) sur les 7 derniers jours")
            POIDS_SCA = (("Céréales, tubercules, racines", 2), ("Légumineuses, oléagineux", 3), ("Légumes et feuilles", 1),
                         ("Fruits", 1), ("Viande, poisson, œufs", 4), ("Lait et produits laitiers", 4),
                         ("Sucre", 0.5), ("Huile, graisses", 0.5))
            cols = st.columns(4)
            jours_sca = [cols[i % 4].number_input(nom, min_value=0, max_value=7, value=3, key=f"sca{i}")
                         for i, (nom, _) in enumerate(POIDS_SCA)]
            st.markdown("**Accès à la nourriture (HFIAS)** : au cours des 4 dernières semaines")
            FREQ = {"Jamais": 0, "Rarement (1 à 2 fois)": 1, "Parfois (3 à 10 fois)": 2, "Souvent (plus de 10 fois)": 3}
            QH = ("Inquiétude de manquer de nourriture", "Impossible de manger les aliments préférés", "Régime peu varié",
                  "Aliments non désirés mangés", "Repas plus petit que nécessaire", "Moins de repas par jour",
                  "Aucune nourriture dans le ménage", "Coucher en ayant faim", "Une journée et une nuit sans manger")
            cols = st.columns(3)
            hfias_rep = [FREQ[cols[i % 3].selectbox(f"Q{i + 1}. {q}", list(FREQ), key=f"hf{i}")] for i, q in enumerate(QH)]
            st.markdown("**Stratégies d'adaptation (rCSI)** : nombre de jours (0 à 7) sur les 7 derniers jours")
            cols = st.columns(5)
            strat = {k: cols[i].number_input(R["strategies_rcsi"][k]["intitule"], min_value=0, max_value=7, value=0, key=f"rc{k}")
                     for i, k in enumerate(("moins_preferes", "emprunt", "portions", "adultes", "repas"))}
            st.markdown("**Dépenses du dernier mois (FCFA)**")
            c1, c2 = st.columns(2)
            dep_alim = c1.number_input("Dépenses alimentaires", min_value=0, value=40000, step=1000)
            dep_tot = c2.number_input("Dépenses totales", min_value=1, value=100000, step=1000)

        submitted = st.form_submit_button("Lancer l'évaluation", type="primary")

    if submitted:
        if dep_alim > dep_tot:
            st.error("Les dépenses alimentaires ne peuvent pas dépasser les dépenses totales.")
            return
        nouveau = {
            "id": m_id.strip(),
            "quartier": quartier,
            "taille": taille,
            "sca": sum(j * w for j, (_, w) in zip(jours_sca, POIDS_SCA)),
            "hfias_reponses": hfias_rep,
            "strategies": strat,
            "revenu": {"niveau": 0, "dep_alim": dep_alim, "dep_tot": dep_tot},
            "facteurs": [],
            "assistance": [],
        }
        st.session_state.data["menages"].append(nouveau)
        sauver_donnees()
        st.success(f"Ménage {nouveau['id']} évalué et sauvegardé.")
        with st.container(border=True):
            render_diagnostic_card(nouveau, evaluer(nouveau, R))


def page_menages():
    render_header(
        "Dossiers des ménages",
        "Explorez les fiches individuelles, facteurs de vulnérabilité et plans d'action",
        action_label="Ajouter un ménage",
        target_page=pg_nouveau,
    )

    menages = tous()
    if not menages:
        st.info("Aucun dossier disponible.")
        return

    res = tout_evaluer()
    col_list, col_detail = st.columns((1, 2))

    with col_list:
        with st.container(border=True):
            search = st.text_input("Rechercher (ID ou quartier)", placeholder="Ex: M-001, Foto...")
            filtre_niv = st.multiselect(
                "Filtrer par niveau",
                options=sorted(NIV.keys()),
                format_func=lambda k: NIV[k],
            )

            filtered = [
                m
                for m in menages
                if (search.lower() in m["id"].lower() or search.lower() in m.get("quartier", "").lower())
                and (not filtre_niv or res[m["id"]]["niveau"] in filtre_niv)
            ]

            if not filtered:
                st.warning("Aucun ménage ne correspond aux filtres.")
                return

            ids = [m["id"] for m in filtered]
            sel_id = st.radio(
                "Sélectionner un dossier",
                options=ids,
                format_func=lambda mid: f"{mid} · {NIV[res[mid]['niveau']]}",
            )

    with col_detail:
        menage = next(m for m in menages if m["id"] == sel_id)
        with st.container(border=True):
            render_diagnostic_card(menage, res[menage["id"]])


def page_regles():
    render_header("Règles & Référentiel", "Seuils de classification et base de connaissances")
    t1, t2 = st.tabs(("Seuils & Règles (JSON)", "Requêtes SPARQL"))
    with t1:
        regles = json.loads(F_REGLES.read_text(encoding="utf-8"))
        cl = regles["classification"]
        st.markdown("##### Seuils modifiables")
        st.caption("Ces valeurs sont écrites dans `regles.json` : le programme n'a pas à être modifié (besoin BNF3).")
        c1, c2, c3 = st.columns(3)
        with c1:
            part = st.slider("R1 · part des dépenses alimentaires (facteur économique)", 0.30, 0.95,
                             float(regles["R1"]["seuil_part_alimentaire"]), 0.01)
            sca_pauvre = st.number_input("R2 · SCA pauvre jusqu'à", 1.0, 112.0, float(cl["R2_SCA"]["bandes"][0]["max"]), 0.5)
            sca_limite = st.number_input("R2 · SCA limite jusqu'à", 1.0, 112.0, float(cl["R2_SCA"]["bandes"][1]["max"]), 0.5)
        with c2:
            b1 = st.number_input("R4 · rCSI classe 1 jusqu'à", 0, 56, int(cl["R4_RCSI"]["bandes"][0]["max"]))
            b2 = st.number_input("R4 · rCSI classe 2 jusqu'à", 0, 56, int(cl["R4_RCSI"]["bandes"][1]["max"]))
            b3 = st.number_input("R4 · rCSI classe 3 jusqu'à", 0, 56, int(cl["R4_RCSI"]["bandes"][2]["max"]))
        with c3:
            rcsi_min = st.number_input("R6 · rCSI à partir de (cas critique)", 0, 56, int(regles["R6"]["rcsi_min"]))
            nb_fact = st.number_input("R7 · nombre de facteurs graves pour relever le niveau", 1, 10, int(regles["R7"]["nb_min_facteurs"]))
        erreurs = []
        if sca_pauvre >= sca_limite:
            erreurs.append("Le seuil « pauvre » du SCA doit être inférieur au seuil « limite ».")
        if not (b1 < b2 < b3):
            erreurs.append("Les bornes du rCSI doivent être croissantes.")
        for e in erreurs:
            st.error(e)
        if st.button("Enregistrer les seuils", type="primary", disabled=bool(erreurs), icon=":material/save:"):
            regles["R1"]["seuil_part_alimentaire"] = float(part)
            cl["R2_SCA"]["bandes"][0]["max"] = float(sca_pauvre)
            cl["R2_SCA"]["bandes"][1]["max"] = float(sca_limite)
            for b, v in zip(cl["R4_RCSI"]["bandes"][:3], (b1, b2, b3)):
                b["max"] = int(v)
            regles["R6"]["rcsi_min"] = int(rcsi_min)
            regles["R7"]["nb_min_facteurs"] = int(nb_fact)
            F_REGLES.write_text(json.dumps(regles, ensure_ascii=False, indent=2), encoding="utf-8")
            st.success("Seuils enregistrés. Les évaluations des pages suivantes utilisent les nouvelles valeurs.")
            st.rerun()
        with st.expander("Voir le fichier regles.json complet"):
            st.code(F_REGLES.read_text(encoding="utf-8"), language="json")
    with t2:
        st.caption("Les 17 questions de compétence, posées en SPARQL à l'ontologie (`ontologie_dschang_complete.owl`, générée par `python moteur.py --kobo`, ou à défaut `ontologie_dschang.owl`).")
        owl = BASE / "ontologie_dschang_complete.owl"
        if not owl.exists():
            owl = BASE / "ontologie_dschang.owl"
        if not owl.exists() or not F_SPARQL.exists():
            st.warning("Fichier `ontologie_dschang.owl` ou `requetes.sparql` introuvable. Lancez d'abord `python moteur.py`.")
            return
        import re
        from rdflib import Graph
        texte = F_SPARQL.read_text(encoding="utf-8")
        prefixe = re.search(r"^PREFIX .*$", texte, re.M).group(0)
        blocs = re.findall(r"^# (QC\d+) \| (.*)\n(.*)$", texte, re.M)
        choix = st.selectbox("Question de compétence", blocs, format_func=lambda b: f"{b[0]} · {b[1]}")
        g = Graph()
        g.parse(owl, format="xml")
        res = g.query(prefixe + "\n" + choix[2])
        cols = [str(v) for v in res.vars]
        lignes = [["" if c is None else c.toPython() for c in l] for l in res]
        if lignes:
            st.dataframe(pd.DataFrame(lignes, columns=cols), hide_index=True, width="stretch")
        else:
            st.info("Aucun résultat.")
        with st.expander("Voir la requête SPARQL"):
            st.code(choix[2], language="sparql")


pg_accueil = st.Page(page_accueil, title="Accueil", icon=":material/dashboard:", default=True, url_path="accueil")
pg_nouveau = st.Page(page_nouveau, title="Nouveau diagnostic", icon=":material/add_circle:", url_path="nouveau")
pg_menages = st.Page(page_menages, title="Dossiers des ménages", icon=":material/folder_shared:", url_path="menages")
pg_regles = st.Page(page_regles, title="Règles et référentiel", icon=":material/rule:", url_path="regles")

st.navigation([pg_accueil, pg_nouveau, pg_menages, pg_regles]).run()
