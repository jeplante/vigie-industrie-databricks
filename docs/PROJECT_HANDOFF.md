# PROJECT HANDOFF - vigie-industrie-databricks

**Mise a jour : 2026-11-29 (America/Toronto)** (section 11; les sections 2 a 10 datent du 2026-09-04)
**Repo :** `C:\Users\jerom\vigie_databricks`
**GitHub :** `jeplante/vigie-industrie-databricks`
**Branche / HEAD de reference :** `main` / `c5057cb` avant integration locale Finance 0.5.0

> **ETAT VERIFIE.** Les Slices 7 et 8 sont commitees et poussees. Le depot est propre et `main` est synchronisee avec `origin/main`. Le critere des lignes differees de la Slice 8 a ete verifie le 4 septembre 2026 sur le run `937246177868747`.

## 1. Objectif

Ce fichier est la memoire technique canonique du projet. Il permet a une nouvelle tache Codex, ChatGPT ou GitHub Copilot de reprendre sans reconstruire les decisions des Slices 0 a 6.

Le projet combine un pipeline financier Bronze/Silver/Gold, une App Databricks Streamlit en lecture seule et un pipeline News avec enrichissement IA natif Databricks.

## 2. Etat des Slices

| Slice | Resultat | Git |
|---|---|---|
| 0 - Fondation | Terminee et validee | `d6a2146` |
| 1 - Bronze | Terminee, durcie, validee | `bc28df3` |
| 2 - Silver | Terminee et validee | `035a6b6` |
| 3 - Gold | Terminee et validee | `96aafa9` |
| 4 - Job financier | Terminee et validee | `2933dc1` |
| 5 - App + Unity Catalog | Terminee et validee | `d7971d1` |
| 6 - News + IA | Terminee, validee, poussee | `1135f73` |
| 7 - News live | Terminee et validee | `32a9e5b` |
| 8 - Observabilite IA | Terminee et validee | `b492753` |
| 9 - Fiabilite sorties IA | Terminee et validee | `HEAD` |
| 10 - Contrat vigie assurance | Integre localement, politique produit versionnee | travail courant 0.5.0 |
| 11 - Acquisition documents Finance | Retrieval borne teste hors ligne; live non active | travail courant 0.5.0 |
| 12 - Extraction deterministe | Integree localement; fixtures seulement | travail courant 0.5.0 |
| 13 - Publication atomique | Point d'entree, audit et last-known-good integres localement | travail courant 0.5.0 |
| 14 - Secours IA Finance | Contrat local Databricks Model Serving; appel live non valide | travail courant 0.5.0 |
| 15 a 17 - News assureurs a exploitation | Non commencees | - |

Le commit Slice 6 porte le message peu descriptif `update`, mais contient exactement les 20 chemins attendus : 586 insertions et 4 suppressions. La Slice 8 arrive via deux commits au message identique (`3f59d0b`, `d16e550`) reconcilies par le merge `b492753`. Ne pas reecrire l'historique pour renommer ces commits.

## 3. Architecture durable

```text
Donnees financieres
  -> workspace.vigie.bronze_observations
  -> workspace.vigie.silver_observations
  -> workspace.vigie.gold_observations
  -> App Streamlit (lecture seule)

News
  -> workspace.vigie.bronze_news
  -> workspace.vigie.silver_news
  -> workspace.vigie.news_ai_enrichment (audit : workspace.vigie.news_ai_run_audit)
  -> workspace.vigie.gold_news
  -> section News de l'App (lecture seule)
```

Principes :

- logique metier dans `src/vigie_databricks`;
- points d'entree de taches minces;
- tables durables dans `workspace.vigie`;
- objets de tests isoles par UUID et supprimes au teardown;
- Jobs Finance et News independants;
- App strictement read-only;
- modele IA configurable et appels idempotents;
- appels modele plafonnes par run (`max_model_calls`, defaut 10) et audites par `job.run_id`;
- aucun secret OpenAI externe.

## 4. Environnement local

- Repo cible : `C:\Users\jerom\vigie_databricks`.
- Ancien repo : `C:\Users\jerom\vigie_industrie`, lecture seule.
- Python cible : 3.12.
- Profil Databricks : `jeplante`.
- CLI disponible dans l'extension VS Code Databricks.
- Warehouse : Serverless Starter Warehouse, ID `9afffea8b155f79d`.
- App : `vigie-gold-viewer`.
- Databricks Connect est le gate Spark/Delta principal.
- Java/Spark local reste optionnel.

## 5. Objets et ressources Databricks

### Unity Catalog

Objets financiers :

- `workspace.vigie.bronze_observations`;
- `workspace.vigie.silver_observations`;
- `workspace.vigie.gold_observations`.

Objets News :

- `workspace.vigie.bronze_news`;
- `workspace.vigie.silver_news`;
- `workspace.vigie.news_ai_enrichment`;
- `workspace.vigie.news_ai_run_audit`;
- `workspace.vigie.gold_news`.

Comptes confirmes le 4 septembre : Finance 3/3/2; News 45/45/45/45.

### Jobs

Job financier :

- nom versionne : `vigie-slice4-bronze-silver-gold`;
- ID : `319208446632488`;
- template : `databricks_slice4_job.template.json`;
- chaine : Bronze -> Silver -> Gold.

Job News :

- nom : `vigie-slice6-news-ai`;
- ID : `1118291153119927`;
- template : `databricks_slice6_news_job.template.json`;
- chaine : Bronze News -> Silver News -> IA -> Gold News;
- schedule actif : `0 0 0/6 * * ?` (`America/Toronto`), UNPAUSED;
- budget IA : `max_model_calls=10`, audit `workspace.vigie.news_ai_run_audit`;
- wheel deploye : `vigie_databricks_foundation-0.4.0-py3-none-any.whl`.

### App

- nom : `vigie-gold-viewer`;
- URL connue : `https://vigie-gold-viewer-7474651721951651.aws.databricksapps.com`;
- resource binding : `sql_warehouse`;
- configuration versionnee : `workspace.vigie.gold_observations` et `workspace.vigie.gold_news`;
- panneau sante read-only du dernier audit IA (`workspace.vigie.news_ai_run_audit`);
- service principal : `app-338nse vigie-gold-viewer`
  (`c3560961-d1b6-4253-8b9a-d299f857f393`);
- privileges read-only verifies : `USE_SCHEMA` sur `workspace.vigie` et
  `SELECT` sur `gold_observations`, `gold_news` et `news_ai_run_audit`;
- aucun pipeline declenche par l'App.

## 6. Slices 0 a 6

### Slice 0 - Fondation

Squelette du repo, package Python, `pyproject.toml`, `databricks.yml`, architecture et tests. Decision : petites slices, notebooks minces et logique dans le package.

### Slice 1 - Bronze

Ingestion Delta idempotente, deduplication et audit. Le hardening a distingue idempotence d'etat et no-op operationnel : un rerun identique produit zero insertion et zero mise a jour.

### Slice 2 - Silver

Normalisation et validation Bronze -> Silver, protegee par tests unitaires et Databricks Connect.

### Slice 3 - Gold

Mart comparatif deterministe par entreprise et metrique : periodes/valeurs courantes et precedentes, changements, direction et audit.

### Slice 4 - Job financier

Orchestration native Bronze -> Silver -> Gold. Les anciens objets `workspace.default.vigie_slice4_*` ont ete remplaces par le contrat durable en Slice 5.

### Slice 5 - App et housekeeping

App Streamlit en lecture seule via SQL Warehouse. Creation de `workspace.vigie`, migration vers les objets durables et cleanup automatique des tables de test UUID. Cause racine traitee : accumulation d'objets de tests dans `workspace.default`.

### Slice 6 - News et IA

Acceptance sur fixture RSS de deux articles. Pipeline Bronze/Silver/IA/Gold News. Endpoint natif `databricks-gpt-oss-20b`, sortie JSON stricte, validation stricte et provenance conservee.

Identite d'enrichissement : `article_id + content_hash + prompt_version + model_name`. Un rerun identique a produit `model_calls=0`.

Derniers gates connus :

- 25 tests locaux;
- 9 tests Databricks Connect;
- Job News SUCCESS;
- App RUNNING et HTTP 200;
- comptes financiers inchanges;
- modules financiers `bronze.py`, `silver.py`, `gold.py` inchanges;
- aucun secret externe ni dependance OpenAI.

### Slice 7 - News live

Deux feeds Atom du Quotidien de Statistique Canada (Fabrication, Commerce
international), acquisition bornee a 25 articles par source et par run,
schedule 6 h actif. Contrat IA `slice7-news-enrichment-v2`. Details et
acceptation dans `docs/SLICE7_PLAN.md`.

### Slice 8 - Observabilite et budget IA

Budget dur `max_model_calls=10` par run, selection deterministe par
`article_id`, statut `budget_deferred` sans appel modele, table d'audit
`workspace.vigie.news_ai_run_audit` (une ligne idempotente par `job.run_id`)
et panneau sante read-only dans l'App. Wheel `0.4.0`. Details dans
`docs/SLICE8_PLAN.md`.

Derniers gates connus :

- acceptation budget zero : run `433107641891201`, 0 appel, 43 succes
  conserves, 2 lignes differees;
- traitement progressif des differees : run manuel `937246177868747` du
  2026-09-04, `model_calls=2` sur budget 10, 43 succes non retraites,
  0 ligne differee restante, tables reconciliees a 45;
- la cause des 2 `invalid_output` recurrents est diagnostiquee et corrigee
  en Slice 9 (voir `docs/SLICE9_PLAN.md`).

## 7. Verification Databricks du 3 septembre 2026

Confirme :

- `HEAD` et `origin/main` = `1135f73`;
- arbre de travail propre avant ajout de la documentation;
- commit Slice 6 contient les 20 fichiers attendus;
- les deux Jobs existent avec leurs bons noms, parametres et objets durables;
- dernier run du Job financier : `SUCCESS`;
- dernier run du Job News : `SUCCESS`;
- Job News sans schedule;
- les sept tables Delta managees existent;
- comptes Finance 3/3/2 et News 2/2/2/2;
- App `vigie-gold-viewer` presente avec le bon Warehouse et la bonne URL;
- Warehouse `9afffea8b155f79d` present.

Etat d'exploitation :

- Warehouse `STOPPED` par auto-stop, zero session active;
- App `UNAVAILABLE`, compute `STOPPED`, message : arret en raison du statut workspace/account;
- aucun Job, App, Warehouse ou modele n'a ete demarre pendant le gate;
- un smoke UI demandera un redemarrage explicite de l'App et possiblement du Warehouse.

## 7.1 Verification Databricks du 4 septembre 2026

Confirme :

- run manuel du Job News `937246177868747` : `SUCCESS`;
- audit : `model_calls=2` <= `max_model_calls=10`, `deferred_rows=0`;
- les 2 lignes `budget_deferred` de l'acceptation budget zero ont ete
  traitees (statut final `invalid_output`, memes 2 articles qu'a la
  baseline Slice 8);
- aucun appel modele pour les 43 enrichissements deja reussis;
- aucune duplication d'audit pour un meme `run_id`;
- comptes reconcilies : Bronze/Silver/Enrichissement/Gold News a 45;
- schedule News actif (`0 0 0/6 * * ?`, `America/Toronto`, UNPAUSED);
- App `vigie-gold-viewer` RUNNING, compute ACTIVE;
- pipeline financier et Job financier inchanges.

## 7.2 Verification Databricks de la Slice 9 - 4 septembre 2026

Confirme :

- wheel `vigie_databricks_foundation-0.4.1-py3-none-any.whl` actif dans le
  Job News;
- run manuel `732901390317600` : `SUCCESS`;
- les 2 articles Survey Methodology auparavant `invalid_output` sont
  maintenant `succeeded` avec categories `["other"]`;
- audit : 45 entrees, `model_calls=2` <= budget 10, 45 succes, 0 erreur,
  0 sortie invalide et 0 differee;
- les 43 enrichissements deja reussis n'ont pas ete retraites;
- comptes Bronze/Silver/Enrichissement/Gold News reconcilies a 45;
- pipeline financier et Job financier inchanges.

## 8. Decisions structurantes

1. Tester, revoir, commiter et pousser chaque slice avant la suivante.
2. Utiliser Databricks Connect comme gate Spark/Delta.
3. Garder les objets durables dans `workspace.vigie`.
4. Nettoyer automatiquement les objets UUID de tests.
5. Garder l'App en lecture seule.
6. Separer les Jobs Finance et News.
7. Sauter les appels IA si contenu, prompt et modele sont inchanges.
8. Ne pas ajouter scoring, sentiment, RAG ou agent sans besoin valide.
9. Plafonner les appels modele par run et auditer chaque execution par `job.run_id`.

## 9. Risques et lecons

- L'idempotence d'etat ne garantit pas un no-op operationnel.
- L'isolation UUID sans cleanup peut saturer Unity Catalog.
- Un probe de connectivite ne doit pas devenir une dependance produit.
- Une erreur IA doit etre persistee sans corrompre Silver.
- Les droits d'utilisation des feeds live doivent etre valides avant adoption.
- Ne jamais reset/clean le repo sans verifier les changements utilisateur.
- Ne jamais conclure qu'un Job est sain a partir d'un ancien snapshot.
- Un site d'assureur peut fermer l'acces aux lecteurs automatises sans preavis (Sun Life, DataDome, 2026-11-21):
  chercher une source officielle equivalente (SEC EDGAR) plutot que contourner la protection.

## 10. === RESUME HERE ===

### Etat

Slices 7, 8 et 9 terminees et verifiees. Tous les criteres d'acceptation de
la Slice 8 sont confirmes, dont le traitement progressif des lignes
differees. La Slice 9 a corrige les 2 `invalid_output` recurrents : le run
`732901390317600` a consomme 2 appels sur budget 10, a conserve les 43
succes existants et a enrichi les 2 lignes restantes avec `["other"]`.

### Action 1 - Surveiller les runs planifies

Le schedule 6 h est actif. Surveiller les prochaines lignes de
`workspace.vigie.news_ai_run_audit` : `model_calls <= 10`, compteurs
reconcilies, aucune source en echec.

### Action 2 - Prochaine portee

La feuille de route du produit cible est dans
`docs/INSURER_VIGIE_ROADMAP.md`. Les choix produit des Slices 10 a 14 sont
versionnes dans `config/finance_policy.yaml`. La prochaine action est le gate
Databricks du wheel 0.5.0 et du point d'entree `finance_publish` sur fixture :
tests Databricks Connect, run borne, rerun idempotent, audit
`workspace.vigie.finance_run_audit`, documents
`workspace.vigie.financial_documents`, reconciliation et verification du
last-known-good. Le Job reste sans schedule. L'acquisition live ne
sera activee qu'apres ce gate. Ne pas ajouter RAG, agent, sentiment ou scoring.

### Validation locale et Databricks Connect de la version 0.5.0

Confirme le 4 septembre 2026 :

- suite locale hors marqueurs Databricks reussie;
- wheel `vigie_databricks_foundation-0.5.0-py3-none-any.whl` construit;
- gate Databricks Connect complet reussi, sauf l'acceptation News live
  volontairement desactivee par `RUN_SLICE7_LIVE`;
- upserts Delta idempotents confirmes pour les documents et l'audit Finance;
- regression Spark Connect News corrigee par un schema Bronze explicite;
- tables de test UUID nettoyees;
- wheel, configuration et fixture televerses dans
  `/Users/jerome.plante@hotmail.com/vigie_databricks_finance`;
- Job Finance `319208446632488` migre vers `finance_publish` et wheel 0.5.0;
- premier run `647115018039226` SUCCESS : 4 insertions, comptes
  Bronze/Silver/Gold 7/7/6, aucune ligne rejetee, reconciliations a zero;
- rerun `429054234619694` SUCCESS : zero insertion, zero mise a jour, zero
  suppression et comptes inchanges 7/7/6;
- deux lignes `current` dans `workspace.vigie.finance_run_audit`, une par run;
- aucun schedule Finance actif.
- CI GitHub requiert l'extra `local_spark` car les modules de tests importent
  le code Spark pendant la collecte, meme lorsque les marqueurs Databricks sont
  exclus.

Prochaine action : implementer et accepter la chaine d'acquisition live vers
`workspace.vigie.financial_documents` et le volume brut avant toute activation
du schedule. Conserver le mode fixture comme acceptance reproductible.

### Finance live 0.6.3 - validation du 5 septembre 2026

- sources officielles mises a jour pour Great-West et iA; Sun Life accepte les
  periodes compactes comme `q226`;
- Job `319208446632488` migre vers `finance_live`, wheel 0.6.3, mode par defaut
  `dry_run=true`, toujours sans schedule;
- Volume `workspace.vigie.finance_raw` cree;
- dry-run `299021816442080`: 3 sources valides sur 4, 15 KPI, Manuvie rejetee
  (`no_report_with_explicit_period`) car sa page anti-bot ne fournit aucun
  rapport au client automatise;
- runs persistants `895665963091838` et `857444811722347`: 3 PDF conserves,
  3/4 sources, 15 KPI, puis 2 documents `unchanged` et 1 retente avec le meme
  hash; audits `stale`;
- Gold preserve a 6 lignes. Ne pas activer le schedule avant validation de la
  quatrieme source Manuvie.

### Finance live 0.6.4 - mise en production du 5 septembre 2026

- endpoint officiel Manuvie: rapport aux actionnaires
  `MFC_SR_YYYY_QN_EN.pdf`, avec sondage borne aux six trimestres les plus
  recents et arret au premier PDF valide;
- dry-run `987606988079233` SUCCESS: 4/4 sources, 20 KPI, aucune erreur;
- runs persistants `536588018199228` et `670694216184031` SUCCESS;
- rerun: zero insertion ou mise a jour Bronze/Silver/Gold, reconciliations a
  zero, 3 documents `unchanged`, un document retente avec hash identique;
- comptes finaux Bronze/Silver/Gold: 27/27/23;
- schedule quotidien `0 15 6 * * ?`, `America/Toronto`, `UNPAUSED`, avec
  `dry_run=false`.

### Finance live 0.7.0 - exploitation du 5 septembre 2026

- run persistant `340701954183438` SUCCESS: audit `current`, 4/4 sources,
  20 observations candidates, 1 document `fetched`, 3 `unchanged`;
- aucune insertion ou mise a jour Bronze/Silver/Gold et reconciliations a zero;
- `ai_model_calls=0`: aucun appel IA inutile; `retention_deleted_files=0` car
  aucun PDF n'avait depasse 365 jours;
- alertes courriel du Job en cas d'echec; une source manquante provoque l'echec
  du Job et utilise la meme alerte;
- retention executee a chaque run persistant: PDF bruts apres 365 jours,
  documents `failed` apres 30 jours et audits `stale` apres 90 jours; les audits
  `current` sont conserves;
- App enrichie avec sante Finance et provenance par KPI: fraicheur, periode et
  lien vers le document officiel;
- le premier run planifie suivant est attendu le 6 septembre 2026 apres 06:15
  `America/Toronto`; son statut ne doit etre declare SUCCESS qu'apres controle
  effectif du run et de son audit.
- reprise locale: 73 tests hors Spark/Connect passes. Le confinement des chemins
  de retention utilise maintenant les chemins resolus; wheel reconstruit et televerse.
- CLI retrouve dans `.vscode/extensions/databricks.databricks-2.16.0-win32-x64/bin`.
  Droits SELECT accordes aux deux tables via le client ID du service principal.
- deploiement App `01f1a957840b1ca7b7768a039ab34854` SUCCEEDED et App RUNNING,
  verifies le 5 septembre; schedule et notifications d'echec confirmes via API.

### Etat live observe - 6 octobre 2026 (lecture seule)

Jobs (workspace `dbc-aa63f707-8316`) :

| Job | Schedule | Derniers runs observes |
|---|---|---|
| vigie-finance-live | 06:15 UNPAUSED | SUCCESS du 3 au 6 octobre; audit `current`, 4/4 sources |
| vigie-official-investor-news | toutes les 6 h UNPAUSED | SUCCESS (4 runs du 6 octobre) |
| vigie-operations-monitor | 06:45 UNPAUSED | FAILED du 3 au 6 octobre au moins (voir ci-dessous) |
| vigie-editorial-news | (supprime le 2026-10-07) | remplace par la tache editorial_news du Job vigie-official-investor-news |
| vigie-pnc-acquisition-review | aucun | 2 derniers runs FAILED (20 et 21 septembre) |
| vigie-finance-history-publish | aucun | non examine |

Le monitor d'exploitation echouait par conception : il exigeait les KPI du
dernier trimestre civil termine des le lendemain de sa fin. Des le 1er octobre
il reclamait donc le 2026-Q3 (publie en novembre) et levait 4 alertes critiques
par jour pour MFC, SLF, GWO et IAG, ce qui noyait la vraie alerte
`app_unavailable` (App arretee a 06:45 le 6 octobre, RUNNING plus tard le meme
jour). Correctif fusionne (PR #21) : le trimestre attendu est celui termine
depuis au moins 50 jours (`REPORTING_LAG_DAYS`). **Le Job deploye garde
l'ancienne logique tant que le wheel n'est pas reconstruit et redeploye.**

L'App : cache `st.cache_data` de 300 s sur les lectures publiees et sur les
audits/alertes (PR #19); rerun apres 60 s de 6,2 s a 1,3 s. Le premier
chargement local reste d'environ 11 s (connexion).

### Mesures de performance de l'App - 6 octobre 2026

Cache `st.cache_data` de 300 s (PR #19). Avec le warehouse chaud, ouvrir la
connexion coute environ 1,7 s (profil 0,95 s, session 0,7 s) et chaque requete
0,2 a 0,5 s; le premier chargement de la page vie reste de l'ordre de 5 s. Le
surcout de 8 a 10 s observe en debut de journee etait le demarrage a froid du
warehouse serverless arrete. Executer 8 requetes sur 4 threads avec une seule
connexion fonctionne (3,6 s a 2,2 s), mais le gain est trop faible pour justifier
un changement de `gold_data.py` maintenant.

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
  quota d'usage et non facture) et envoie un courriel d'echec, comme
  vigie-app-start, vigie-finance-live et vigie-official-investor-news.
- vigie-official-investor-news persiste (dry_run=false) depuis le 2026-10-07 (wheel 0.10.13); idempotent (0 insertion, 0 mise a jour).
- vigie-finance-live tourne sur le wheel 0.10.9 (correctifs de la revue Codex).
- Actualites P&C: Job `vigie-pnc-news` (199998716914987, 06:20 quotidien, dry_run=false, courriel d'echec,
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
  sa version d'avant la PR #74 (git); procedure en docs/RUNBOOKS.md §6.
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
