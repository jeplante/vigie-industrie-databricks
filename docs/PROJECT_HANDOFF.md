# PROJECT HANDOFF - vigie-industrie-databricks

**Mise a jour : 2026-11-29 (America/Toronto)**
**GitHub :** `jeplante/vigie-industrie-databricks`, branche `main`
**Workspace :** `dbc-aa63f707-8316` (Databricks Free Edition)

> **ETAT VERIFIE le 2026-11-29** en lecture de l'API Jobs, de l'App et de `workspace.vigie`. Le monitor
> (`42907463807788`) est `healthy` pour 2026-Q3. Ce fichier decrit l'etat; les procedures sont dans
> `docs/RUNBOOKS.md` et les idees dans `docs/BACKLOG.md`. Le code et la configuration executable font autorite.

## 1. Objectif

Ce fichier est la memoire technique canonique du projet : il permet a une nouvelle session (Claude Code, Codex,
ChatGPT, Copilot) de reprendre sans reconstruire les decisions.

La Vigie surveille quatre assureurs vie canadiens (MFC, SLF, GWO, IAG) et, dans un domaine isole, quatre assureurs
P&C (IFC, AV, TD, DFY) :

- KPI financiers trimestriels tires des rapports officiels, publies en Bronze/Silver/Gold;
- actualites officielles et medias sectoriels, vie et P&C;
- App Databricks Streamlit en lecture seule, avec un chat borne de chaque cote;
- monitor d'exploitation qui fait echouer son Job a la moindre alerte (visible dans l'App; aucun courriel depuis le 2026-12-26).

## 2. Etat des tranches

Les Slices 0 a 18 sont integrees dans `main`. Le detail historique est dans git et dans les plans de tranche
(`docs/SLICE7_PLAN.md` a `docs/SLICE9_PLAN.md`, `docs/PNC_BUILD_PLAN.md`, `docs/SLICE18_PNC_UI_ALIGNMENT.md`,
`docs/superpowers/plans/`).

| Tranches | Contenu |
|---|---|
| 0 a 5 | Fondation, Bronze/Silver/Gold Finance, Job Finance, App en lecture seule, schema durable `workspace.vigie` |
| 6 a 9 | Pipeline News medaillon avec enrichissement IA, budget d'appels et audit (legacy, voir section 3) |
| 10 a 14 | Contrat assureurs versionne, acquisition et extraction deterministe des rapports, validation et publication avec last-known-good, secours IA Finance (`docs/INSURER_VIGIE_ROADMAP.md`) |
| 15 | Actualites officielles des assureurs (puis medias sectoriels, tache `editorial_news`) |
| 16 | Experience de vigie dans l'App (comparaisons, historique, provenance, sante, chat) |
| 17 | Orchestration et exploitation : schedules, courriels d'echec, monitor, retention |
| 18 | Alignement de l'interface P&C sur la vie |
| P&C | Domaine isole IFC, AV, TD, DFY (`docs/PNC_BUILD_PLAN.md`), publication automatique depuis le 2026-10-07 |

Depuis : version du paquet **0.10.22** (`pyproject.toml`). Derniers changements notables : monitor qui accepte un
trimestre plus recent que prevu (PR #73), exercice de retour arriere de l'App (PR #72), Sun Life lue sur SEC EDGAR
(PR #74, 2026-11-29).

## 3. Architecture

```text
Finance vie (vigie-finance-live, quotidien)
  rapports officiels (manulife.com, SEC EDGAR pour Sun Life, greatwestlifeco.com/canadalife.com, ia.ca)
  -> financial_documents + volume finance_raw (PDF/HTML bruts, retention 365 j)
  -> extraction deterministe (secours IA borne, 0 appel en regime normal)
  -> bronze_observations -> silver_observations -> gold_observations   (audit : finance_run_audit)
  Historique : finance_history_candidates -> finance_history_validated (vigie-finance-history-publish, manuel)

Actualites vie (vigie-official-investor-news, toutes les 6 h)
  -> official_news (audit official_news_audit, statut par source)
  -> editorial_news (medias sectoriels)

P&C (vigie-pnc-news, quotidien) - domaine isole, config/pnc
  -> pnc_official_news, pnc_editorial_news (audit pnc_news_audit)
  -> pnc_financial_documents + volume pnc_finance_raw -> pnc_candidates -> pnc_gold_observations (audit pnc_run_audit)

App vigie-gold-viewer (lecture seule, SQL Warehouse) <- tables publiees ci-dessus
Monitor (vigie-operations-monitor) -> operations_monitor_audit
```

Tables legacy conservees mais plus alimentees ni affichees : `bronze_news`, `silver_news`, `news_ai_enrichment`,
`news_ai_run_audit`, `gold_news` (pipeline Statistique Canada des Slices 6 a 9, retire le 2026-09-06, voir
`docs/NEWS_DECOMMISSION.md`). L'App garde `news_ai_run_audit` dans sa configuration.

Principes :

- logique metier dans `src/vigie_databricks`, points d'entree de taches minces dans `tasks/`;
- tables durables dans `workspace.vigie`; objets de test isoles par UUID et supprimes au teardown;
- App strictement en lecture seule; aucun pipeline declenche par l'App;
- publication Finance : un lot incomplet (une source ou un KPI attendu manquant) n'avance pas Bronze/Silver/Gold et
  preserve la derniere publication valide. **Elle n'est pas atomique entre tables** (trois ecritures successives);
- actualites : les sources qui repondent sont publiees, une source en echec est nommee et fait echouer le Job;
- P&C isole : configuration, volume, tables et chat separes; seul `pnc_discovery.USER_AGENT` est reutilise par
  `sec_edgar.py`;
- valeur absente = `N/A` explicite, jamais une valeur d'une autre periode;
- modele IA : `databricks-gpt-oss-20b` heberge par Databricks, aucune API externe ni cle.

## 4. Environnement de travail

- Python 3.12; installation `python -m pip install -e ".[dev,local_spark]"` (l'extra `local_spark` est requis meme
  hors Spark : les tests importent le code Spark a la collecte).
- Gate local (comme la CI GitHub) : `python -m pytest -m "not databricks_connect and not databricks_runtime" -q`.
  La CI fixe Java 17. Un `module not found: io.delta#delta-spark` en CI est un echec reseau de Maven : la CI garde ces jars
  en cache et reessaie; si l'erreur revient quand meme, relancer.
- Gate Databricks Connect : `python -m pytest -m databricks_connect -q -rs` (acces workspace requis).
- Aucun test ne doit atteindre SEC EDGAR : `tests/conftest.py` fait echouer tout acces reseau a `sec_edgar`.
- Poste local historique : repo `C:\Users\jerom\vigie_databricks`, profil CLI `jeplante`, CLI fourni par l'extension
  VS Code Databricks. Les sessions Claude Code dans le cloud n'ont pas le CLI : elles passent par l'API REST,
  authentifiee par le proxy.
- SQL Warehouse : Serverless Starter Warehouse `9afffea8b155f79d`.

## 5. Objets et ressources Databricks

### Unity Catalog (`workspace.vigie`)

- Finance vie : `financial_documents`, `finance_run_audit`, `bronze_observations`, `silver_observations`,
  `gold_observations`, `finance_history_candidates`, `finance_history_validated`, `finance_history_publish_audit`.
- Actualites vie : `official_news`, `official_news_audit`, `editorial_news`.
- P&C : `pnc_financial_documents`, `pnc_candidates`, `pnc_gold_observations`, `pnc_run_audit`,
  `pnc_official_news`, `pnc_editorial_news`, `pnc_news_audit`.
- Exploitation : `operations_monitor_audit`, `finance_blocked_observations`, `vigie_highlights` (faits saillants), `vigie_alerts` (messages vie et P&C, separes par
  `universe`). L'App lit `vigie_highlights`, `vigie_alerts` et, depuis le 2026-12-26 seulement, `operations_monitor_audit` : avant, son bandeau
  rouge ne pouvait pas s'afficher et seul le courriel du monitor avertissait.
- Volumes : `finance_raw`, `pnc_finance_raw`.
- Legacy (voir section 3) : `bronze_news`, `silver_news`, `news_ai_enrichment`, `news_ai_run_audit`, `gold_news`.

### Jobs (heure de Toronto, etat du 2026-11-29)

| Job | ID | Schedule | Wheel | Taches |
|---|---|---|---|---|
| vigie-finance-live | `319208446632488` | 06:15 quotidien | 0.10.30 | `finance_live` |
| vigie-pnc-news | `199998716914987` | 06:20 quotidien | 0.10.31 | `pnc_news` -> `pnc_acquire` |
| vigie-app-start | `494550201015118` | 06:30 quotidien | 0.10.23 | `app_start` |
| vigie-operations-monitor | `737745708117826` | 06:45 quotidien | 0.10.32 | `operations_monitor` |
| vigie-official-investor-news | `1118291153119927` | toutes les 6 h | 0.10.24 | `official_news` -> `editorial_news` |
| vigie-finance-history-publish | `623558766235360` | aucun (manuel, `dry_run=true` par defaut) | 0.10.30 | `finance_history_extract` -> `finance_history_publish` |

- Les Jobs planifies ont `dry_run=false`; aucun n'envoie de courriel depuis le 2026-12-26.
- Les wheels sont versionnes et jamais ecrases, dans `vigie_databricks_finance/` (vie et monitor) et
  `vigie_pnc/<version>/` (P&C) sous le dossier utilisateur du workspace.
- Reglages reels des Jobs : `deploy/jobs/<job>.json`, tenus a jour par `scripts/deploy_vigie.py` (`check`, `release`,
  `deploy`, `rollback`; `docs/RUNBOOKS.md` §6). Une release `<zone>/<version>/` est immuable (wheel, `config/`,
  empreintes SHA-256).
- Depuis le 2026-11-30, les six Jobs tournent sur des releases immuables 0.10.23 (`vigie_databricks_finance/0.10.23/`
  pour la vie, le monitor et app-start; `vigie_pnc/0.10.23/` pour `vigie-pnc-news`). L'ancien dossier partage
  `vigie_databricks_finance/config` a ete supprime le 2026-12-07 avec l'accord du user (aucun Job ne le lisait, une
  semaine de runs planifies sans echec, contenu identique a `config/` de main); les trois fichiers de retour arriere
  du 2026-11-30 qui y pointaient ont ete retires de `deploy/rollback/` (historique git). `vigie-pnc-acquisition-review` a ete supprime le 2026-11-30 (reglages dans `deploy/retired/`).
- Plus de gabarits `databricks_*.json` a la racine (supprimes le 2026-12-01) : un Job se recree avec
  `deploy_vigie.py create` depuis `deploy/jobs/` ou `deploy/retired/`.

### App

- nom : `vigie-gold-viewer`; URL : `https://vigie-gold-viewer-7474651721951651.aws.databricksapps.com`;
- ressources : `sql_warehouse` et `vigie_chat_endpoint` (droit CAN_QUERY sur le modele de chat);
- service principal : `app-338nse vigie-gold-viewer` (`c3560961-d1b6-4253-8b9a-d299f857f393`), SELECT seulement
  sur les tables qu'elle lit (`docs/RUNBOOKS.md` §8);
- source deployee depuis le 2026-12-01 : release immuable `vigie_gold_viewer_releases/9975ab20c434/` (deploiement
  `01f1ed7f028414edbbf46554e014736a`). `vigie-app-start` relance chaque matin le dernier deploiement en recopiant son
  dossier source, d'ou l'obligation d'une release (`app-release` puis `app-deploy`, `docs/RUNBOOKS.md` §7); reglages
  versionnes dans `deploy/app/vigie-gold-viewer.json`. L'ancien dossier mutable `vigie_gold_viewer` n'est plus lu;
- la Free Edition arrete le compute de l'App en cours de journee (« workspace or account status »); `vigie-app-start`
  la redemarre a 06:30;
- l'App coute 0,5 DBU/h tant qu'elle tourne; `vigie-app-start` la demarre avant le monitor.
- mise en page depuis le redesign du 2026-12-20 (`docs/superpowers/specs/2026-12-20-app-redesign-design.md`) : en-tete
  d'une ligne (univers, trimestre, voyant d'etat), alertes critiques, comparatif avec une colonne par assureur, puis
  onglets Historique, Par compagnie, Actualites, Questionner la Vigie et Etat des sources; barre laterale fermee et
  compacte; l'univers consulte est garde dans l'URL (`?univers=`). Aucune donnee de Desjardins (employeur du user)
  n'entre dans la Vigie, par decision du user;
- bascule Trimestre / Cumul annuel (vie, depuis le 2026-12-21, `?base=cumul`) : resultat de base et resultat net
  additionnes T1..Tn depuis `silver_observations`, N/A s'il manque un trimestre; BPA et ROE N/A (non additifs);
  LICAT et actifs en fin de periode. L'onglet Historique suit la meme bascule;
- l'extraction Finance recoit la periode : dans un T4, une valeur annuelle est ignoree, et une valeur placee apres le
  libelle d'un autre resultat n'est pas retenue; la publication de l'historique rejette un T4 >= 2,5 x la mediane
  T1-T3 (`q4_value_looks_annual`). Corrige le 2026-12-21 (0.10.28) : 19 valeurs MFC, iA et GWO;
- 0.10.29 (deploye le 2026-12-25; 53 valeurs MFC precisees, 4 ajoutees) : valeurs exactes de Manuvie lues dans les tableaux et actifs totaux
  du T4 lus dans le rapport T1 suivant (`docs/superpowers/specs/2026-12-24-mfc-exact-values-design.md`).
- 0.10.32 (en production le 2026-12-26 : `vigie-operations-monitor`, App `9c322ba25be7`; `vigie-pnc-news`
  reste en 0.10.31, rien n'y change). Gates Databricks Connect (13 tests, 1 saute par defaut) et runtime (1) passes par un run ponctuel
  dans le workspace : le proxy des sessions cloud bloque HTTP/2, donc Databricks Connect. Contenu : texte d'Aviva, deux controles de sens de plus, dates et message de validation de l'App; RUNBOOKS 9 quinquies. L'alerte courriel
  des nouveautes, creee le meme jour, a ete retiree a la demande de l'utilisateur : ne pas la recreer; les ecarts restent dans l'App. Les courriels d'echec des six Jobs
  sont retires aussi : les pannes se voient dans l'App ou lors d'une revue des runs, demandee de temps a autre par l'utilisateur.
- 0.10.31 (en production le 2026-12-26, App f2555df22dca; 8 ratios cumules et 7 textes relus ecrits, valeurs existantes inchangees; retour arriere App 40d74c979559) : cumul annuel P&C et faits saillants par assureur; voir la spec du 2026-12-26 et RUNBOOKS 9 quinquies.
- 0.10.30 (en production le 2026-12-26, App 40d74c979559; 1 valeur corrigee sur 456, versions precedentes Bronze 141,
  Silver 133, Gold 136) : alertes d'ecart, blocage des valeurs vie implausibles et correction de l'actif
  administre d'iA au T4 2025 (341,1 G$ au lieu de 3,8) : `docs/superpowers/specs/2026-12-25-movement-alerts-and-value-checks-design.md`.
- P&C : le tableau et le clavardage montrent le trimestre fiscal de TD dont la cloture est la plus proche du trimestre civil
  de reference, au plus 45 jours apres (`current_pnc_rows`) : T4 2026 (31 octobre) avec T3 2026 civil (en production le 2026-12-25, App 52b25bac375e);
- donnee de test `IAG-2026-AN-assets_under_management` (250 G$, issue de `tests/fixtures`) supprimee le 2026-12-25 de
  Bronze (version precedente 139) et Silver (131); elle n'etait ni dans Gold ni dans l'App.

## 6. Sources

| Assureur | Finance | Actualites officielles |
|---|---|---|
| MFC | rapport aux actionnaires `MFC_SR_YYYY_QN_EN.pdf`, sondage borne a 6 trimestres | communique de resultats (PDF) |
| SLF | 6-K de Sun Life sur SEC EDGAR (`sec_edgar.py`) : rapport aux actionnaires, sinon communique de resultats | ligne de resultats du 6-K + jusqu'a 3 annonces financieres deposees par son agent (0.10.23) |
| GWO | page des rapports financiers (greatwestlifeco.com, documents sur canadalife.com) | salle de presse |
| IAG | page des relations investisseurs ia.ca | salle de presse (API mensuelle) |

- Sun Life : sunlife.com refuse tout lecteur automatise depuis le 2026-11-21 (DataDome). EDGAR exige une identite
  declaree avec contact. `www.sunlife.com` reste un hote autorise pour les observations deja publiees. Le Q4 n'est
  pas encore eprouve (idee 9 du backlog).
- P&C : rapports et salles de presse d'Intact, Aviva Canada, TD Assurance et Definity, definis dans `config/pnc/`.
  Canadian Underwriter refuse les lecteurs automatises et n'est pas utilise.
- Lacunes structurelles assumees, affichees comme telles : Aviva (pas de ratio combine trimestriel isole hors Q1,
  ratios semestriels et annuels publies a part), TD (segment combine), pertes catastrophiques publiees par TD seul,
  ROE operationnel sur douze mois glissants.

## 7. Exploitation et surveillance

- Le monitor (06:45) controle : publication Finance `current`, quatre sources Finance, KPI du trimestre attendu
  (`current_quarter_incomplete`), valeurs anormales (`current_value_anomalous`), App disponible
  (`app_unavailable`), fraicheur des actualites (`news_stale`), pic de calcul (`usage_spike`, seuil de 30 DBU/jour),
  et les alertes P&C (`pnc_quarter_incomplete`, `pnc_value_anomalous`, `pnc_results_announced`).
- Trimestre attendu : celui termine depuis au moins 50 jours (`REPORTING_LAG_DAYS`). Un trimestre plus recent que
  prevu n'est pas une alerte (PR #73).
- Une tache en echec est reessayee une fois par la plateforme : deux lignes d'audit par run en echec persistant.
- Free Edition : quota d'usage non publie; un depassement arrete le calcul pour le reste de la journee.
- Verification quotidienne, pause, relance, restauration Delta, retour arriere du wheel ou de l'App, droits et
  exercice de panne : `docs/RUNBOOKS.md`.

## 8. Decisions structurantes

1. Tester, revoir, commiter et pousser chaque tranche avant la suivante; une PR par tranche.
2. Databricks Connect est le gate Spark/Delta; le deploiement et le live se valident a part, par dry-run.
3. Objets durables dans `workspace.vigie`; nettoyage automatique des objets de test UUID.
4. App en lecture seule.
5. Jobs independants par domaine (Finance, actualites, P&C, monitor).
6. Extraction deterministe d'abord; IA seulement pour les KPI manquants, plafonnee par run et auditee.
7. Pas de scoring, sentiment, RAG ou agent sans besoin valide.
8. Un KPI absent reste `N/A`; aucune substitution d'une autre periode ou d'un autre perimetre.
9. Publication P&C automatique depuis le 2026-10-07 (`pnc_discovery.py`, `pnc_auto_review.py`), sur decision du
   user; la fiche manuelle `config/pnc/reviewed_evidence.yaml` reste pour les exceptions.
10. Quand un site ferme l'acces, chercher une source officielle equivalente; ne jamais contourner une protection.

## 9. Risques et lecons

- L'idempotence d'etat ne garantit pas un no-op operationnel.
- L'isolation UUID sans cleanup peut saturer Unity Catalog.
- Un probe de connectivite ne doit pas devenir une dependance produit.
- Une erreur IA doit etre persistee sans corrompre Silver.
- Les droits d'utilisation des sources live doivent etre valides avant adoption.
- Ne jamais reset/clean le repo sans verifier les changements utilisateur.
- Ne jamais conclure qu'un Job est sain a partir d'un ancien snapshot.
- Un site d'assureur peut fermer l'acces aux lecteurs automatises sans preavis (Sun Life, DataDome, 2026-11-21):
  chercher une source officielle equivalente (SEC EDGAR) plutot que contourner la protection.
- Retirer un hote autorise peut invalider des observations deja publiees qui le citent.
- Un wheel monte en version emporte tous les changements depuis le wheel deploye : comparer les modules du Job
  avant de deployer.
- Le dossier de configuration du workspace n'est pas versionne : le comparer au depot avant de le modifier.
- Le monitor doit tolerer le calendrier reel de publication (ecart de 50 jours, trimestre plus recent accepte).

## 10. === RESUME HERE ===

Etat au 2026-11-29 : tout est vert (monitor `healthy`). Point ouvert : le Q4 2026 de Sun Life sur EDGAR, a verifier
vers le 2027-02-17 (idee 9 de `docs/BACKLOG.md`). Le detail de reprise suit en section 11.

## 11. Instruction exacte de reprise

```text
Reprends vigie-industrie-databricks avec docs/PROJECT_HANDOFF.md.

Verifie d'abord Git (main synchronise, aucune PR ouverte) puis l'etat live en
lecture seule: Jobs, derniers runs, operations_monitor_audit. Les Slices 10 a 18
sont integrees. Etat au 2026-10-07:
- vigie-app-start (06:30) demarre l'App avant le monitor (06:45); l'App consomme
  0,5 DBU/h tant qu'elle tourne (jusqu'a 12 DBU/jour).
- Le monitor (wheel 0.10.11) alerte aussi sur un pic de consommation de calcul
  (`usage_spike`, seuil empirique de 30 DBU/jour, argument --max-daily-dbus; workspace en Free Edition, donc
  quota d'usage et non facture).
- vigie-official-investor-news persiste (dry_run=false) depuis le 2026-10-07 (wheel 0.10.13); idempotent (0 insertion, 0 mise a jour).
- vigie-finance-live tourne sur le wheel 0.10.9 (correctifs de la revue Codex).
- Actualites P&C: Job `vigie-pnc-news` (199998716914987, 06:20 quotidien, dry_run=false,
  wheel 0.10.12 dans `vigie_pnc/0.10.12/`). Quatre salles de presse approuvees (`config/pnc/news_sources.yaml`:
  Intact et Definity en RSS, Aviva Canada en liste HTML, TD Stories filtre sur TD Insurance), tables P&C
  separees `pnc_official_news` et `pnc_news_audit` (statut par source dans `per_source_json`). Contexte seulement,
  jamais un KPI. Le service principal de l'App a SELECT sur ces deux tables et sur `pnc_run_audit` et
  `pnc_financial_documents` (droits accordes le 2026-10-07 avec l'accord du user, SELECT seulement).
- L'App deployee == main: barre laterale commune vie/dommages, memes onglets Synthese et Par compagnie des deux cotes
  (un sous-onglet par assureur avec indicateurs, historique et actualites filtrables).
- Chat "Questionner la Vigie" des deux cotes (modele Databricks `databricks-gpt-oss-20b` heberge par Databricks, aucune API
  externe ni cle; l'App l'appelle avec son identite, droit CAN_QUERY). Volet dommages: `pnc_chat.py` (contexte P&C seulement,
  conversation separee, consigne P&C, reponses deterministes pour les consultations et les lacunes connues Aviva/TD, secours
  deterministe, `reasoning_effort=low` car ce modele a sature son budget de jetons en raisonnant). Les citations hors contexte
  et les KPI inconnus sont supprimes; la prose du modele n'est PAS verifiee (erreur observee: un ratio combine pris pour un
  ratio de sinistres sur une question ouverte; les comparaisons chiffrees passent d'abord par le repondeur deterministe).
  Le chat vie est inchange (sans reasoning_effort).
- Parite vie / dommages (0.10.15): page dommages sans drapeau d'activation; graphique d'historique commun
  (`history_chart.py`, specification Vega-Lite, couleurs de marque) avec cumul annuel et reperage des pics (le
  resultat net P&C en est exclu: la regle vie masquait 6 trimestres revus); medias sectoriels P&C dans
  `pnc_editorial_news` (Canadian Underwriter refuse les lecteurs automatises: non utilise); variations P&C colorees
  selon le sens favorable de `config/pnc/metrics.yaml`; meme regle de publication des actualites dans les deux
  univers; alertes P&C du monitor (voir RUNBOOKS). Reste volontairement different: les indicateurs, par nature.
- Publication P&C automatique (0.10.16): la revue humaine par trimestre est remplacee par `pnc_auto_review.py` et la
  recherche manuelle des rapports par `pnc_discovery.py`, dans la tache `pnc_acquire` de `vigie-pnc-news`.
- Sobriete (2026-10-08): cache de l'App a 1 h; mode hors ligne (`snapshot.py`, `scripts/record_app_snapshot.py`,
  `scripts/run_app_offline.py`) pour tester l'App sans warehouse; controle `misdated_figures` (variation rapportee a
  la mauvaise periode), 0 faux positif sur 98 chiffres de reponses P&C enregistrees.
- Chat, fiabilite (2026-10-08): `answer_check.py` signale aussi un vrai chiffre attribue au mauvais indicateur
  (`mislabelled_figures`), un montant ecrit dans la mauvaise unite (`misscaled_figures`, ex. 0,716 M$ pour 0,716 G$) et
  un chiffre prete a la mauvaise compagnie (`misattributed_figures`); chaque constat s'ajoute a la mise en garde, sans
  bloquer. Le chat vie recoit 6 trimestres d'historique valide (sans les pics masques du graphique) et l'unite de chaque
  indicateur. Mesure sur 4 series de 16 questions reelles: les erreurs reellement commises par le modele (ratio combine
  appele ratio de sinistres, BPA appele resultat net par action, revenu de Definity prete a Intact, unites) sont signalees;
  chaque faux positif observe a ete corrige et fige en test (`tests/test_answer_checks.py`). Les controles s'abstiennent
  quand l'appariement chiffre/indicateur ou chiffre/compagnie n'est pas ecrit (listes « respectivement », « IFC et DFY ... »).
- Chat, ajouts du 2026-10-07 (PR #55): `reasoning_effort=low` aussi cote vie (mesure sur 12 appels reels: 784 a 411 jetons en
  moyenne, 4,1 s a 2,5 s); `answer_check.py` signale (sans bloquer) les chiffres avec unite qu'aucune valeur du contexte n'explique
  (0 faux positif sur 64 chiffres reels; il NE detecte PAS un vrai chiffre rattache au mauvais indicateur); reponses directes pour la
  variation annuelle (meme trimestre, meme base de calendrier) et le classement, vie et dommages; une question qui demande une
  explication (pourquoi, resume, que retenir) va au modele au lieu d'une consultation partielle. `pnc_yoy.py` est partage par la page
  et le chat.
- Audit des actualites vie: `official_news_audit.per_source_json` (colonne ajoutee par mergeSchema le 2026-10-07, wheel 0.10.13).
  Le Job `vigie-official-investor-news` ecrit toujours une ligne d'audit, meme si une source echoue (lot non publie,
  dernier lot valide preserve), et la barre laterale vie nomme la source en echec.
Etat au 2026-11-29 (source Sun Life sur SEC EDGAR, wheel 0.10.22, PR #74):
- sunlife.com refuse tout lecteur automatise depuis le 2026-11-21 (HTTP 403, protection DataDome, `robots.txt` compris):
  Finance live et actualites vie ont echoue du 21 au 29 novembre (dernier bon document SLF: Q3 2026, acquis le 20).
  Changer le User-Agent ne suffit pas; contourner DataDome est exclu.
- La Finance SLF lit les 6-K deposes par Sun Life elle-meme sur EDGAR (CIK 1097362, `sec_edgar.py`): source
  `slf_sec_edgar_filings` dans `config/sources.yaml`, hotes `data.sec.gov` et `www.sec.gov`. Piece retenue: rapport
  aux actionnaires (EX-99.1), sinon communique de resultats. `www.sunlife.com` reste un hote autorise car les
  observations deja publiees citent ses documents. EDGAR exige une identite declaree avec contact: celle de
  `pnc_discovery.USER_AGENT` est reutilisee (seule la chaine est partagee avec le P&C).
- L'actualite officielle SLF est une seule ligne « Sun Life — Resultats financiers <trimestre> » tiree du 6-K de
  resultats; les autres annonces de Sun Life ne sont plus reprises. L'App accepte l'hote `www.sec.gov`.
- Deploye le 2026-11-29 avec l'accord du user: wheel 0.10.22 pour `vigie-finance-live` (avant 0.10.19) et
  `vigie-official-investor-news` (avant 0.10.15), seul `environments` change; `sources.yaml` remplace dans le
  dossier config du workspace; App redeployee (seul `gold_data.py` change). Le monitor reste sur 0.10.21.
- Valide en production: dry-run puis run reel Finance (`911139436051019`, 4/4 sources, 0 appel IA, audit `current`;
  les 6 KPI SLF 2026-Q3 lus sur EDGAR sont identiques a ceux tires du PDF de sunlife.com), actualites
  (`1066424183653505`, 4/4 sources), monitor (`42907463807788`, `healthy` pour 2026-Q3).
- Retour arriere: repointer les deux Jobs sur 0.10.19 et 0.10.15 (wheels conserves) et remettre `sources.yaml` dans
  sa version d'avant la PR #74 (git); procedure en docs/RUNBOOKS.md §6 bis.
- Point ouvert: le Q4 (pas de rapport aux actionnaires, communique de resultats seulement) n'est teste que sur des
  depots reconstitues. Idee 9 de docs/BACKLOG.md; rappel programme dans la session Claude Code pour le 2027-02-17.
Decisions du 2026-10-07 (a ne pas rouvrir sans raison):
- Collecte P&C des KPI: d'abord gardee manuelle, puis RENDUE AUTOMATIQUE le meme jour a la demande du user (revue
  humaine jugee superflue): voir RUNBOOKS, « Publication P&C automatique ». Aviva (pas de COR trimestriel isole hors Q1)
  et TD (segment combine) restent des lacunes structurelles.
- Quota: aucun changement. La Free Edition ne publie pas son quota (depassement = calcul arrete le reste de la
  journee); des journees a 17-19 DBU ont eu lieu sans arret. L'alerte `usage_spike` est le voyant. Reduire
  `vigie-app-start` aux jours ouvrables seulement si un Job echoue pour cause de ressources.
- Sources d'actualites P&C: relues; `robots.txt` des 4 sites autorise les chemins lus (Definity et TD demandent un delai
  de 10 s entre requetes: une seule requete par source et par run).
- Job herite `vigie-editorial-news`: supprime (sa tache editoriale vit dans `vigie-official-investor-news`);
  configuration de recreation sauvegardee hors depot.
- Staging `pnc_candidates`: 216 lignes dont un seul groupe en double (contenus differents); aucun nettoyage necessaire,
  le publisher regroupe les identiques.
- Export des observations Gold (Slice 16): non realise, le besoin n'est pas valide.
- Performance: premier chargement du volet vie ramene de 12,8 s a 5,4 s par regroupement des requetes (26 a 17).
Points ouverts:
1. Les runs planifies du 2026-10-08 (06:15 finance, 06:20 actualites P&C, 06:30 App, 06:45 monitor) sont les
   premiers sur les derniers wheels; les relire.
2. Les procedures de pause, de `RESTORE` et de retour arriere de docs/RUNBOOKS.md n'ont jamais ete executees.

Procedures de reprise (pause, relance, restauration, retour arriere, droits, exercice de panne): docs/RUNBOOKS.md.

Preserve le pipeline financier, les Jobs independants, le cleanup Unity Catalog,
l'idempotence IA et le plafond d'appels modele. Aucune publication, aucun
schedule ni aucun changement de Job sans autorisation explicite.
```
