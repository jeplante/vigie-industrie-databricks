# Trous de l'historique et bascule Trimestre / Cumul annuel — conception

Date : 2026-12-21. Demande : « un toggle entre YTD et QTD » et « beaucoup de trous dans les graphiques du bas
(spécialement Manuvie) ». Décisions de l'utilisateur : réextraire les T4 de Manuvie depuis les rapports officiels et
ajouter un contrôle; en cumul annuel, BPA et ROE affichent N/A.

## Diagnostic (2026-12-21, workspace)

- `silver_observations` est complet : 19 trimestres par série vie, aucune valeur nulle. Les trous viennent du masquage
  d'affichage `flag_suspicious_history` (point ≥ 2,5 × ses voisins), qui cache à raison des valeurs fausses.
- Manuvie, T4 2022 à 2025, `core_earnings` et `net_income` : la valeur publiée est le **chiffre annuel** (6,2 / 7,3,
  6,7 / 5,1, 7,2 / 5,4, 7,5 / 5,6 G$). L'extracteur prend la première valeur après le libellé; dans le communiqué T4,
  c'est le titre annuel (« Manulife reports 2022 net income of $7.3 billion, core earnings of $6.2 billion »).
- Même défaut, autre forme : la valeur suivant le libellé appartient à **un autre indicateur**.
  - Manuvie 2023-Q3 `core_earnings` = 1,0 (c'est le résultat net; le rapport dit 1,7 G$ / 1 743 M$).
  - iA `core_earnings` 2022-Q1, 2023-Q1, 2023-Q2, 2023-Q4 = résultat net (151, 270, 196, 248 M$ au lieu de
    193, 217, 247, 236 M$).
- Les rapports bruts sont conservés dans `/Volumes/workspace/vigie/finance_raw/` avec leur SHA-256; une relecture hors
  ligne de l'extracteur actuel sur les 76 documents retenus reproduit exactement les 452 candidats publiés.

## Correction des données

1. `extract_finance_metrics(company_id, content, contract, reporting_period=None)` :
   - **garde annuelle** (document T4 seulement) : une valeur est écartée lorsque la phrase qui la porte la désigne comme
     annuelle (`in 2024` juste après la valeur, ou `reports 2024` / `full year` avant le libellé dans la même phrase);
     la recherche continue jusqu'à la valeur trimestrielle;
   - **garde de libellé étranger** : une valeur est écartée lorsqu'entre le libellé et la valeur apparaît le libellé
     d'un autre indicateur (résultat net pour le résultat de base et l'inverse).
   Les deux appelants (`finance_live`, `finance_history_extract`) passent la période. Le T4 2026 de Manuvie
   (février 2027) passe donc par la même garde.
2. Contrôle de publication : dans `finance_history`, un T4 additif ≥ 2,5 × la médiane des T1–T3 de la même année est
   rejeté (`q4_value_looks_annual`), quelle que soit l'origine du texte.
3. Republier par le Job existant `vigie-finance-history-publish` (extraction depuis les documents conservés, puis
   publication Bronze → Silver → Gold avec restauration en cas d'échec). Aucune saisie manuelle de valeur.

Preuve avant publication : relecture hors ligne ancien / nouvel extracteur sur les 76 documents; seules les 13 valeurs
ci-dessus changent, chacune égale au chiffre trimestriel du rapport source.

## Bascule Trimestre / Cumul annuel (App, univers vie)

- Un `st.segmented_control` « Trimestre | Cumul annuel » à côté du choix d'univers, mémorisé dans `?base=`.
- Comparatif en cumul annuel : résultat de base et résultat net = somme T1…Tn de l'année de la période de référence,
  variation vs la même somme de l'année précédente; N/A si un trimestre manque. BPA et ROE : N/A avec une note
  (« non additifs »). LICAT et actifs : valeur de fin de période, inchangée. En-tête : « Cumul T1–T3 2026 ».
- L'onglet Historique suit la même bascule (le sélecteur « Base » de l'onglet disparaît).
- Dommages : hors périmètre (ratios non additifs, historique trimestriel incomplet).

## Critères d'acceptation

1. Relecture hors ligne : exactement les 13 valeurs listées changent, aux valeurs des rapports; les 439 autres sont
   identiques.
2. Après republication : plus aucun point masqué pour Manuvie et iA sur le résultat de base et le résultat net.
3. Un T4 annuel injecté dans un test est rejeté par l'extracteur et par le contrôle de publication.
4. En cumul annuel, le comparatif montre pour 2026-Q3 la somme T1–T3 et la variation vs 2025, N/A pour BPA et ROE.
5. Gate local vert; `run_app_offline.py --check` sans exception; captures au premier écran toujours conformes.

## Hors périmètre

Contrôle de rapprochement somme des trimestres = annuel publié; libellés lisibles du sélecteur d'indicateur;
période de référence P&C (TD).
