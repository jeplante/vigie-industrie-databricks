# Runbooks d'exploitation - Vigie assurance (Databricks)

**Etat observe le 2026-10-07.** Les valeurs (identifiants de Jobs, versions de wheel) changent: relire
l'etat reel avec `databricks jobs get <id>` avant d'agir, et mettre ce document a jour apres un changement.
**Statut des procedures** (2026-10-07). Eprouvees en conditions reelles: relance avec et sans `dry_run` (4), pause et reprise d'un
schedule (3), `RESTORE` d'une table Delta (5), migration et retour arriere de la configuration d'un Job (6, sur un Job jetable
supprime ensuite), sauvegarde/deploiement/verification de l'App (7, sens aller), droits de lecture (8), lecture de la consommation (9),
exercice de panne (10). **Jamais executee**: le retour arriere de l'App (7, sens retour): redeployer volontairement une ancienne
version en production a ete refuse par le garde-fou de la session; a executer une premiere fois par le user ou avec une autorisation
explicite, de preference un moment calme.

## 0. Avant toute commande

- Workspace Databricks **Free Edition** (apprentissage): aucune facture, mais un quota de calcul non publie.
  Un depassement arrete le calcul le reste de la journee. Les Apps s'arretent automatiquement apres 24 h, et
  5 taches de Job au plus tournent en meme temps. Voir la section 9.
- Profil CLI: `jeplante` (authentification `databricks-cli`). Verifier: `databricks auth profiles` (colonne Valid).
- **Lancer le CLI depuis un dossier hors du depot** (par exemple `C:\Users\jerom`). Le `databricks.yml` du depot est un
  gabarit de bundle vide avec un hote factice (`https://<your-workspace-host>`): depuis le depot, le CLI le lit et
  refuse le profil (`the host in the profile ... doesn't match the host configured in the bundle`).
- Sous Git Bash, prefixer `MSYS_NO_PATHCONV=1` pour que les chemins `/Workspace/...` ne soient pas reecrits.
- Un `--json @fichier.json` demande l'identifiant du Job **dans** le JSON (`{"job_id": ..., "new_settings": {...}}`).
- Avant de modifier un Job: sauvegarder sa configuration (`databricks jobs get <id> --output json > avant.json`) et
  preparer le fichier de retour arriere en meme temps que le fichier de changement.

## 1. Jobs et cadences

| Job | Id | Cadence (America/Toronto) | Contenu |
|---|---|---|---|
| vigie-finance-live | 319208446632488 | 06:15 quotidien | acquisition et publication Finance vie |
| vigie-pnc-news | 199998716914987 | 06:20 quotidien | actualites P&C, puis decouverte, acquisition et publication automatiques des KPI P&C |
| vigie-app-start | 494550201015118 | 06:30 quotidien | demarre l'App si elle est arretee |
| vigie-operations-monitor | 737745708117826 | 06:45 quotidien | alertes (App, Finance, trimestre vie et P&C, consommation) |
| vigie-official-investor-news | 1118291153119927 | toutes les 6 h | actualites officielles vie et media sectoriel |
| vigie-finance-history-publish | 623558766235360 | manuel | reprise historique Finance (ponctuelle) |

`vigie-pnc-acquisition-review` a ete supprime le 2026-11-30 (inutilise depuis la publication P&C automatique; reglages
conserves dans `deploy/retired/`). Les Jobs planifies envoient un courriel a l'echec. Le monitor **echoue volontairement** s'il detecte une alerte: son
courriel est le canal d'alerte.

**Trimestre vie attendu (depuis 0.10.21).** `current_quarter_incomplete` exige, pour chaque KPI, le dernier trimestre clos
depuis 50 jours **ou un plus recent**: un assureur qui publie avant la fin de ce delai ne declenche plus d'alerte. Les valeurs
rejetees sont controlees a partir de ce meme trimestre.

**Regle de publication des actualites (vie et P&C, depuis 0.10.15).** Les sources qui repondent sont publiees; une source
en echec garde ses derniers articles (le `MERGE` ne supprime jamais), l'audit la nomme et le run echoue pour que le Job
alerte. Medias sectoriels: moins de 2 fils lus fait echouer le run, dans les deux univers.

**Publication P&C automatique (depuis 0.10.16, decision du user du 2026-10-07).** Chaque matin, la tache `pnc_acquire` de
`vigie-pnc-news` (apres les actualites):
1. **decouvre** les nouveaux rapports (`pnc_discovery.py`): communique de resultats d'Intact et de Definity lu dans
   `pnc_official_news`, adresse fixe du rapport TD sondee une fois le trimestre fiscal clos; Aviva toujours indisponible;
   s'il n'y a rien de nouveau, le run s'arrete la (`nothing_new`);
2. **acquiert** les documents trouves vers le staging (`pnc_financial_documents`, `pnc_candidates`);
3. **valide** chaque candidat (`pnc_auto_review.py`): indicateur publiable pour l'assureur, trimestre du document, plages
   des ratios, coherence avec le meme trimestre l'an dernier ou le trimestre precedent, identite sinistres + frais =
   combine, valeur deja publiee identique ou differente; puis la porte de publication habituelle;
4. **publie** les valeurs acceptees dans `pnc_gold_observations` et relit la table. Un candidat rejete n'est pas publie
   et fait echouer le run (courriel).
5. **Aviva Canada** (depuis 0.10.18, `pnc_aviva.py`): ses communiques « posts half-year / full-year results » (aviva.ca,
   lus par le Job d'actualites) donnent le ratio combine canadien non actualise du semestre et de l'annee. Verifie (etiquette
   HY26/FY25 du ratio = periode du titre, base non actualisee declaree, plage plausible) puis publie avec son propre statut
   (`validated_semiannual`, `validated_annual`; periodes `2026-H1`, `2025-FY`). Tout ce qui lit les trimestres l'ignore;
   l'App l'affiche a part dans le panneau Aviva.

Teste sur tout l'historique (2026-10-07): les memes 169 valeurs que la revue humaine, les 2 erreurs d'extraction de
2023 rejetees. Exception: apres inspection, une fiche manuelle dans `config/pnc/reviewed_evidence.yaml` et
`scripts/publish_pnc_reviewed.py --period <trimestre> --publish` publient une valeur rejetee a tort. Essai sans ecriture:
lancer le Job avec `dry_run=true` (decouverte, acquisition et decisions affichees, rien d'ecrit).

**Alertes P&C du monitor (depuis 0.10.15).**
- `pnc_quarter_incomplete` (avertissement): un KPI attendu manque pour le dernier trimestre clos depuis 50 jours, selon le
  calendrier de l'assureur (exercice fiscal de TD: novembre a octobre). Aviva Canada n'est jamais attendu. Action: lire
  la sortie de la tache `pnc_acquire` du dernier run `vigie-pnc-news` (rapport pas encore trouve, ou valeur rejetee).
- `pnc_results_announced` (avertissement): un communique officiel annonce des resultats trimestriels plus recents que la
  derniere publication de cet assureur. Action: meme lecture; normalement publie le matin suivant le communique.
- `pnc_value_anomalous` (critique): un ratio publie sort de sa plage plausible, ou sinistres + frais ne donnent pas le
  ratio combine (tolerance 0,5 pp). Action: verifier le document, corriger par une publication manuelle.
- `pnc_unreadable` (avertissement): le monitor n'a pas pu lire les tables P&C.

**Fraicheur des actualites (depuis 0.10.17).** `news_stale` (avertissement): aucun run d'actualites vie depuis 24 h
(Job toutes les 6 h) ou P&C depuis 36 h (Job quotidien), lu dans `official_news_audit` et `pnc_news_audit`. Un Job qui
ne tourne plus (schedule en pause, Job supprime, quota de calcul atteint) n'envoie aucun courriel d'echec: c'est ce
qui le revele. Action: `databricks jobs list-runs --job-id <id> --limit 3`, puis la section 4.

## 2. Verification quotidienne (5 minutes)

1. Courriel d'echec recu? Si non, passer a 2.
2. `databricks jobs list-runs --job-id <id> --limit 3` pour les 5 Jobs planifies: `SUCCESS`, a l'heure attendue.
3. Monitor: lire la derniere sortie (`databricks jobs get-run-output <task_run_id>`): `alerts` doit etre vide.
4. App: la barre laterale affiche partout `OK` (ou `N/A` pour la lacune Aviva), aucune alerte d'exploitation.
5. Consommation: l'alerte `usage_spike` (seuil empirique de 30 DBU/jour) est le voyant; le detail est lisible dans
   `system.billing.usage`.

## 3. Mettre en pause et reprendre un schedule

*Exercice reel du 2026-10-07 sur `vigie-pnc-news`: pause puis reprise en quelques secondes, etat final identique (cron, fuseau, parametres, courriel, wheel).*

```powershell
# pause (remplacer l'identifiant et reprendre les valeurs de cron/fuseau du Job)
databricks jobs get <id> --output json            # noter quartz_cron_expression et timezone_id
# fichier pause.json: {"job_id": <id>, "new_settings": {"schedule": {"quartz_cron_expression": "<cron>", "timezone_id": "America/Toronto", "pause_status": "PAUSED"}}}
databricks jobs update --json "@pause.json"
```
Reprendre = meme fichier avec `"UNPAUSED"`. Le `schedule` est remplace en bloc: toujours reprendre le cron existant.

## 4. Relancer une source ou un Job

- Essai sans ecriture: `databricks jobs run-now --json '{"job_id": <id>, "job_parameters": {"dry_run": "true"}}'`.
- Une tache en echec est **reessayee une fois par la plateforme** (observe: tentatives 0 et 1): une panne persistante ecrit donc
  deux lignes d'audit par run. L'App lit la plus recente, c'est sans consequence.
- Persistant: meme commande avec `"dry_run": "false"`. Les ecritures sont idempotentes (MERGE sur l'identifiant d'article
  ou d'observation): un second run identique doit afficher 0 insertion et 0 mise a jour.
- Actualites vie: la tache `official_news` ne publie un lot que si les 4 sources repondent (le dernier lot valide est
  preserve). Une source en echec est **nommee** dans `official_news_audit.per_source_json` et dans la barre laterale.
- Actualites P&C: chaque source est independante; les succes sont publies et l'echec est nomme dans
  `pnc_news_audit.per_source_json` (le Job echoue apres l'ecriture pour declencher le courriel).

- Sun Life (SLF) depuis 0.10.22: sunlife.com refuse tout lecteur automatise (HTTP 403, protection DataDome, observe
  depuis le 2026-11-21). La Finance et l'actualite officielle SLF lisent donc les depots 6-K de Sun Life sur SEC EDGAR
  (`sec_edgar.py`): rapport aux actionnaires, sinon communique de resultats (cas du Q4). EDGAR exige une identite
  declaree avec un contact; la Vigie reprend celle des lecteurs P&C. Un 403 d'EDGAR (`Undeclared Automated Tool`)
  signale une identite absente ou refusee; un 403 de sunlife.com n'est plus attendu dans les audits. L'actualite SLF
  = la ligne de resultats du dernier trimestre + jusqu'a 3 annonces financieres (dividendes, debentures, capital)
  deposees par l'agent de Sun Life (piece `ex991.htm` des 6-K; titre et date lus avant la ligne `/CNW/`, une piece
  de forme inconnue est ignoree), depuis 0.10.23.

## 5. Restaurer le dernier etat valide d'une table (Delta)

Les tables Delta gardent leur historique (voyage dans le temps). Procedure type, sur l'entrepot SQL:

```sql
DESCRIBE HISTORY workspace.vigie.<table>;                       -- reperer la version d'avant l'incident
SELECT count(*) FROM workspace.vigie.<table> VERSION AS OF <n>; -- verifier le contenu
RESTORE TABLE workspace.vigie.<table> TO VERSION AS OF <n>;
```
- Finance publiee: `bronze_observations`, `silver_observations`, `gold_observations` sont publiees ensemble par le Job.
  **La publication n'est pas atomique entre tables**: apres une restauration, restaurer les trois a la meme epoque
  puis verifier les comptes (`reconciliation` du Job). Ne jamais presenter cette publication comme atomique.
- P&C publie: `pnc_gold_observations`. Une republication revue passe par `scripts/publish_pnc_reviewed.py`
  (voir `docs/PNC_SOURCE_REVIEW.md`): d'abord sans `--publish`, puis avec, puis relecture independante.
- Journaux et audits (`*_audit`, `pnc_candidates`): ne pas restaurer pour corriger l'App; ce sont des historiques.

**Exercice reel (2026-10-07, table jetable de 3 puis 5 lignes).** `DESCRIBE HISTORY` donne `0 CREATE TABLE`, `1 WRITE` (3 lignes saines),
`2 WRITE` (l'incident: 2 lignes ajoutees). Piege vecu: restaurer a la version 2 est sans effet, c'est l'etat de l'incident; la bonne
version est celle d'**avant** l'incident (1). Le controle `SELECT count(*) ... VERSION AS OF <n>` l'avait montre (5 lignes au lieu de 3):
ne jamais sauter ce controle. `RESTORE TABLE ... TO VERSION AS OF 1` a rendu les 3 lignes saines et a cree lui-meme une nouvelle
version (3, `RESTORE`): l'historique est conserve, l'operation est donc elle-meme annulable.

## 6. Deployer une version (depuis 0.10.22, `scripts/deploy_vigie.py`)

Le depot fait autorite sur les Jobs : `deploy/jobs/<job>.json` contient les reglages reels de chaque Job (utilisateur remplace
par `${user_name}`, aucune adresse versionnee). Une **release** est un dossier immuable `<zone>/<version>/` (zones
`vigie_databricks_finance` et `vigie_pnc`) qui contient le wheel, tout `config/` et `release_manifest.json` (SHA-256 de
chaque fichier). Chaque Job lit la config de sa propre release : plus de dossier `config` partage.

```bash
python scripts/deploy_vigie.py check                      # lecture seule; code 1 si un Job ou une release a derive
python scripts/deploy_vigie.py release --area vigie_databricks_finance           # plan
python scripts/deploy_vigie.py release --area vigie_databricks_finance --apply   # televerse; refuse d'ecraser
python scripts/deploy_vigie.py deploy --job vigie-finance-live --version 0.10.22           # plan
python scripts/deploy_vigie.py deploy --job vigie-finance-live --version 0.10.22 --apply   # + fichier de retour arriere
python scripts/deploy_vigie.py rollback --file deploy/rollback/<fichier>.json --apply
```
- Poste local : ajouter `--profile jeplante`. Session cloud : `DATABRICKS_HOST` suffit, le proxy authentifie.
- `deploy` refuse un Job qui a derive du depot (`check` le nomme), un Job en cours d'execution, une release absente ou
  alteree. Il ne change que les chemins du wheel et de la config (`environments`, `parameters`, `tasks`); schedule,
  valeurs de parametres et courriel restent identiques.
- Ensuite : `dry_run=true` sur le Job (§4), puis commiter `deploy/jobs/` et `deploy/rollback/` mis a jour.
- Changer un reglage de Job a la main (schedule, pause, parametre) rend `check` rouge : relancer `snapshot` et commiter,
  ou annuler le changement.
- Recreer un Job (supprime ou retire dans `deploy/retired/`) : `create --job <nom> [--version V] --apply`; il est cree
  **en pause** sauf `--unpaused`, puis enregistre dans `deploy/jobs/`. Les anciens gabarits `databricks_*.json` de la
  racine ont ete supprimes le 2026-12-01; `deploy/templates/pnc-acquire-oneoff.json` ne sert qu'aux runs ponctuels de
  `scripts/submit_pnc_history.py`.

## 6 bis. Retour arriere d'un wheel ou de la configuration d'un Job (procedure manuelle)

Les wheels sont **versionnes et jamais ecrases** dans `/Users/jerome.plante@hotmail.com/vigie_databricks_finance/`
(Finance, actualites vie, monitor) et `/Users/jerome.plante@hotmail.com/vigie_pnc/<version>/` (Jobs P&C, avec leur config).
Revenir en arriere = repointer le Job sur l'ancien wheel:

```powershell
databricks jobs get <id> --output json > avant.json        # avant le changement
# retour: reappliquer le fichier de retour arriere prepare (environments avec l'ancien wheel)
databricks jobs update --json "@retour.json"
```
**Exercice reel**: un Job jetable (jamais execute) a ete cree sur le wheel 0.10.13, migre vers 0.10.14 puis ramene a 0.10.13 avec le
fichier de retour arriere; seul `environments` change, parametres, schedule et courriel restent identiques. Le Job a ete supprime.

Toujours valider un nouveau wheel par un run `dry_run=true` avant le prochain run planifie, et verifier que le contenu du
wheel est identique aux sources (comparer `vigie_databricks/<module>.py` du wheel aux fichiers du depot).

## 7. Deployer l'App (`scripts/deploy_vigie.py`)

`apps.start` (Job `vigie-app-start`, chaque matin) relance le dernier deploiement **en recopiant son dossier source** : un
fichier modifie a la main dans ce dossier passe donc en production le lendemain. L'App se deploie depuis une release
immuable `vigie_gold_viewer_releases/<empreinte>/` (`apps/gold_viewer` sans caches, nommee par l'empreinte SHA-256 de son
contenu); `deploy/app/vigie-gold-viewer.json` contient ses reglages (nom, description, ressources, dossier source).

```bash
python scripts/deploy_vigie.py app-release            # plan : empreinte et fichiers
python scripts/deploy_vigie.py app-release --apply    # televerse; meme contenu = meme dossier, jamais ecrase
python scripts/deploy_vigie.py app-deploy --release <empreinte>           # plan
python scripts/deploy_vigie.py app-deploy --release <empreinte> --apply   # attend SUCCEEDED, verifie RUNNING/ACTIVE
python scripts/deploy_vigie.py rollback --file deploy/rollback/vigie-gold-viewer-<horodatage>.json --apply
```
- `app-deploy` refuse une App qui a derive du depot, un compute qui n'est pas `ACTIVE` (lancer d'abord
  `vigie-app-start`) ou une release absente ou alteree. Il ecrit un fichier de retour arriere et met a jour
  `deploy/app/`; commiter les deux.
- `check` signale l'etat de l'App, une derive de ses reglages, une release alteree, et a titre d'information un
  `apps/gold_viewer` du depot plus recent que la release deployee.

## 7 bis. Retour arriere de l'App (procedure manuelle)

Source deployee: `/Workspace/Users/jerome.plante@hotmail.com/vigie_gold_viewer`.

```powershell
$p = "/Workspace/Users/jerome.plante@hotmail.com/vigie_gold_viewer"
databricks workspace export-dir $p "C:\sauvegarde\app_avant"             # sauvegarde AVANT de deployer
# copier apps/gold_viewer sans __pycache__, puis:
databricks workspace import-dir "<copie propre>" $p --overwrite
databricks apps deploy vigie-gold-viewer --source-code-path $p
# retour: import-dir depuis la sauvegarde, puis un nouveau apps deploy
```
Verifier ensuite: deploiement `SUCCEEDED`, `databricks apps get vigie-gold-viewer` = `RUNNING` / `ACTIVE`, et la source
deployee identique a `apps/gold_viewer` (`export-dir` puis comparaison fichier par fichier).

Exercice du 2026-10-21 (un jour calme, hors saison de resultats): retour a une sauvegarde (version d'avant la PR #71),
puis retour a la version courante. Chaque `apps deploy` a pris 12 a 13 s; l'App est `UNAVAILABLE` pendant le
deploiement, puis `RUNNING`. La source de chaque deploiement se lit dans
`active_deployment.deployment_artifacts.source_code_path` (`export-dir` de ce chemin pour comparer). Piege vecu: la
copie de retour etait une ancienne copie de `main` (sans la PR #71); le retour a donc deploye une version en retard.
Toujours refaire la copie de retour depuis `apps/gold_viewer` juste avant le retour, et la comparer a `main`.

## 8. Droits de lecture de l'App (lecture seule)

Le service principal de l'App (client id dans `scripts/grant_pnc_app_read.json`) ne recoit que `SELECT`. Accorder:
`databricks grants update table workspace.vigie.<table> --json "@scripts/grant_pnc_app_read.json"`.
Tables P&C lisibles: `pnc_gold_observations`, `pnc_run_audit`, `pnc_financial_documents`, `pnc_official_news`,
`pnc_news_audit`, `pnc_editorial_news`. **Toute nouvelle table lue par l'App doit recevoir ce droit au moment de sa
creation**: le droit est donne table par table, pas sur le schema (oubli vecu le 2026-10-07 avec `pnc_editorial_news`). Verifier: `SELECT grantee, privilege_type FROM workspace.information_schema.table_privileges WHERE table_name = '<table>'`.
L'isolation P&C est une regle du depot: ne pas accorder de droit croise vie/P&C et ne pas melanger les tables.

**Secrets.** Il n'y a aucun secret externe a faire tourner: l'authentification est le profil OAuth du CLI
(`databricks auth login --profile jeplante` pour renouveler) et l'identite de l'App est geree par la plateforme.
Aucun appel a un fournisseur de modele externe; les appels de modele Databricks sont plafonnes dans le code.

## 9. Free Edition: limites et symptomes

- Quota de calcul non publie: un Job qui echoue pour cause de ressources signale un quota atteint. Verifier
  `system.billing.usage` (DBU par jour et par produit). Observe: environ 1,2 DBU/jour pour les Jobs seuls, l'App ajoute
  0,5 DBU/h quand elle tourne (jusqu'a 12/jour), l'entrepot SQL s'ajoute a l'usage; des journees a 17-19 DBU ont eu lieu
  sans arret observe.
- **Depassement vecu le 2026-10-07** (journee de developpement intensive): 41,3 DBU (SQL 21,8, Jobs 8,8, Apps 8,8,
  le reste < 1). Symptome: l'App est arretee par la plateforme avec `compute_status` = `STOPPED`, message
  « App compute was stopped due to workspace or account status » (2026-10-08 01:56 UTC), et le monitor signale
  `app_unavailable` et `usage_spike`. Le seuil se situe donc entre 19 et 41 DBU par jour. Le SQL warehouse est le
  premier poste un jour de developpement: chaque requete le garde allume 10 minutes (`auto_stop_mins`). Pour une
  journee de travail: regrouper les requetes, eviter de lancer l'App en local en boucle, privilegier les runs
  ponctuels sans ecriture au strict necessaire.
- L'App s'arrete apres 24 h: `vigie-app-start` la redemarre a 06:30 (le monitor la controle a 06:45).
- Si le quota est un probleme: limiter `vigie-app-start` aux jours ouvrables (le monitor alertera alors l'App arretee la fin
  de semaine: ajuster en consequence), ou ne demarrer l'App qu'a la demande.

## 9 ter. Combler les trous historiques (rattrapages ponctuels, a faire quand le quota le permet)

Constat du 2026-10-08 sur les tableaux et graphiques:
- **TD 2024 (4 trimestres)**: les rapports TD de 2024 ne donnent que le segment combine Gestion de patrimoine et Assurance;
  les comparaisons des rapports 2025 donnent le resultat net de l'assurance de l'annee precedente (deduit: valeur moins
  variation, ou ecrit: « compared with a loss of $99 million in the prior quarter »). Manifestes:
  `config/pnc/backfill/td-2024-Q1.yaml` a `td-2024-Q4.yaml`; lancer pour chacun un run ponctuel de la tache `pnc_acquire`
  (wheel >= 0.10.19) avec `--manifest <fichier> --persist --auto-publish`. Attendu: 200, 203, 15 et -99 M$.
- **Definity, produits d'assurance 2025-Q4 et 2026-Q1**: l'extracteur actuel les lit (1,2195 et 1,8239 G$); ils manquaient
  parce que les revues manuelles de l'epoque ne les retenaient pas. Meme commande avec `config/pnc/history/2025-Q4.yaml`
  puis `2026-Q1.yaml`: seules les observations absentes sont publiees, les autres sont « deja publiees ».
- **Manuvie, actifs geres et administres (AUMA)**: aucun libelle n'etait configure. Depuis 0.10.19 l'extracteur vie lit
  « AUMA as at <date> was $X trillion » (14 rapports trimestriels 2022-2026 verifies; precision de Manulife: 0,1 T$).
  Depuis 0.10.29, la valeur exacte vient du tableau et le T4 du rapport T1 suivant (`extract_prior_quarter_metrics`).
  Ordre de deploiement imperatif: passer **d'abord** `vigie-finance-live` au nouveau wheel (il publiera l'AUMA du trimestre
  courant au run suivant), **ensuite** le monitor (il attend desormais cet indicateur pour Manuvie). Historique: relancer
  l'extraction historique puis `vigie-finance-history-publish` avec le nouveau wheel.
- Restent structurels: produits d'assurance d'Intact (il publie des primes directes souscrites, un autre indicateur),
  ratios de sinistres et de frais d'Intact (base actualisee), indicateurs de TD autres que le resultat net, trimestres
  d'Aviva (remplaces par ses ratios semestriels et annuels).

## 9 quater. Alertes d'ecart et valeurs bloquees (depuis 0.10.30)

- **Valeur bloquee** (vie) : `finance_live` retient seule une valeur qui s'ecarte d'un facteur 5 (montant) ou de 25 points
  (ratio) a la fois du trimestre precedent et du meme trimestre l'an passe; les autres sont publiees. Elle va dans
  `workspace.vigie.finance_blocked_observations` (remplacee a chaque run complet), fait echouer le monitor (courriel) et l'App
  montre la derniere valeur fiable avec son trimestre et « nouveau trimestre en verification ».
- **La liberer** : verifier le rapport officiel. Si la valeur est vraie, l'inscrire dans `config/finance_approved_values.yaml`
  (valeur exacte), puis publier et deployer une version. Si elle est fausse, corriger l'extraction : ne jamais l'approuver.
- **Alerte d'ecart** (vie et P&C) : ecrite par le monitor dans `workspace.vigie.vigie_alerts`, sans le faire echouer.
  Seuils dans `movement_alerts.py`.
- **Premiere mise en production** : monitor et finance-live en 0.10.30, puis `SELECT` sur `vigie_alerts` au service principal
  de l'App (section 8), une fois la table creee par le premier run reel du monitor. Sans ce droit, l'App reste muette.

## 9 quinquies. Cumul P&C et faits saillants (en production depuis le 2026-12-26, 0.10.31)

Conception : `docs/superpowers/specs/2026-12-26-pnc-year-to-date-and-highlights-design.md`. Mise en production, dans cet ordre :
1. pnc-news et operations-monitor en 0.10.31 (`deploy_vigie.py`), dry run puis run reel de chacun. Le run reel de pnc-news ecrit
   les 8 ratios cumules; celui du monitor cree `vigie_highlights` avec les textes relus.
2. `SELECT` sur `workspace.vigie.vigie_highlights` au service principal de l'App (section 8).
3. Release et deploiement de l'App. Sans ce droit, elle affiche « aucune explication verifiee ».

**Courriel des nouveautes** (0.10.32) : l'alerte SQL `vigie-nouveautes` (`deploy/alerts/vigie-nouveautes.json`) s'execute a 07:10,
apres le monitor, et ecrit seulement s'il y a depuis 24 h un ecart, une valeur retenue ou un texte automatique a relire.
Creer ou mettre a jour : `python scripts/deploy_vigie.py alert [--apply]`; `check` signale toute difference. Elle allume le
warehouse environ 10 minutes par jour (environ 0,7 DBU). Limite : si une execution quotidienne manque, ses nouveautes ne sont pas
renvoyees; elles restent visibles dans l'App.

Corriger un texte : l'ajouter a `src/vigie_databricks/highlights_reviewed.yaml` (citation exacte), puis livrer le monitor.

## 9 bis. Tester l'App sans consommer de quota

Lancer l'App en local contre le warehouse le garde allume (10 minutes apres chaque requete): c'est ce qui a
depasse le quota le 2026-10-07. Pour developper:
1. Une seule fois, quand le quota est disponible: `python scripts/record_app_snapshot.py tmp/app_snapshot.json`
   (environnement Python de l'App, profil `jeplante`). Il parcourt les deux univers et chaque indicateur de
   l'historique, et enregistre chaque requete avec son resultat.
2. Ensuite, sans Databricks: `python scripts/run_app_offline.py tmp/app_snapshot.json` (navigateur) ou
   `... --check` (verification sans interface des deux univers et du cumul annuel). Le chat repond par sa reponse de secours.
Une requete absente de l'instantane leve une erreur qui la nomme: la reenregistrer. `tmp/` n'est pas versionne.
3. Captures et contrôle du premier écran (depuis le 2026-12-20) : `node scripts/capture_app.js tmp/app_snapshot.json tmp/captures`
   (Node avec Playwright; 3e argument optionnel : l'exécutable Python de l'App). Il capture la vie et les dommages à
   1440x900, 1280x720 et 390x844, et échoue si, à 1280x720, le comparatif ne tient pas dans l'écran (alertes critiques
   non comptées) ou défile horizontalement. L'univers s'ouvre avec `?univers=vie` ou `?univers=dommages`; la base avec
   `?base=trimestre` ou `?base=cumul` (cumul annuel, capturé aussi : `vie-cumul-*.png`).
L'App deployee ne definit jamais `VIGIE_OFFLINE_SNAPSHOT` ni `VIGIE_RECORD_SNAPSHOT` (verifie par un test).
Le cache de l'App dure 1 heure (`CACHE_TTL_SECONDS`): les donnees changent une ou deux fois par jour.

## 10. Exercice de panne (sans toucher la production)

La tache `official_news` accepte `--target` et `--audit-table` (par defaut les tables de production) pour pouvoir simuler
une panne dans un schema jetable:

1. `CREATE SCHEMA workspace.vigie_drill;`
2. Lancer un run unique (`databricks jobs submit`) de la tache avec `--config-directory` pointant vers un dossier vide (la
   source Manulife echoue), `--dry-run false`, `--target workspace.vigie_drill.official_news`,
   `--audit-table workspace.vigie_drill.official_news_audit`.
3. Attendu depuis 0.10.15: run `FAILED` (`Official News sources failed: MFC; their last-known articles are kept`), les
   articles des trois autres sources publies dans `official_news` du schema jetable, une ligne d'audit avec
   `sources_succeeded = 3`, `MFC` en `failed` et les trois autres sources en `ok`. (Avant 0.10.15: rien n'etait publie.)
4. `DROP SCHEMA workspace.vigie_drill CASCADE;` (verifier d'abord que le schema ne contient que ces deux tables).

**Resultat observe le 2026-10-07** (wheel 0.10.14, ancienne regle, run unique `vigie-failure-drill`): le run a fini en `FAILED` avec
`Official News source gate failed; last-known-good preserved`; la table `official_news` du schema jetable n'a pas ete creee
(rien n'a ete publie); l'audit contenait `MFC` en `failed` avec sa cause (`Cannot read contract file ...`) et `SLF`, `GWO`,
`IAG` en `ok` (3, 2 et 3 articles lus), en **deux lignes** (une par tentative). Le schema a ete supprime ensuite.
Note: `databricks jobs submit --timeout` n'affiche pas de JSON quand le run echoue; retrouver le run avec
`databricks jobs list-runs --run-type SUBMIT_RUN` puis lire sa sortie.
