# Redesign de l'App : comparaison des concurrents d'abord — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** à l'ouverture, le comparatif du dernier trimestre des quatre concurrents est visible sans défiler, dans les deux univers, avec un en-tête d'une ligne et une barre latérale fermée.

**Architecture:** on garde Streamlit et les modules actuels. Un rendu de tableau transposé commun (une colonne par compagnie, une ligne par indicateur) remplace l'orientation actuelle dans `shared_ui.py`, alimenté par les mêmes fonctions de cellule. Chaque page (vie dans `app.py`, dommages dans `pnc_view.py`) devient : en-tête compact → alertes critiques → comparatif → onglets.

**Tech Stack:** Python 3.12, Streamlit 1.68 (`>=1.46,<2`), pytest, Playwright (captures hors ligne).

**Spec:** `docs/superpowers/specs/2026-12-20-app-redesign-design.md`

## Global Constraints

- Aucune donnée, aucun indicateur, aucune source ajoutés ou retirés ; aucune donnée Desjardins.
- Règles inchangées : N/A explicite ; variation annuelle seulement si le même trimestre de l'année précédente existe ; aucun trimestre antérieur substitué ; liens vers les rapports officiels ; masquage des points historiques suspects.
- Chat inchangé (contenu, contrôles, modèle) ; seul son emplacement change.
- App en lecture seule ; isolation P&C : `pnc_view.py` ne lit que les données P&C qu'on lui passe.
- Parité vie / dommages : même gabarit de page, même rendu de tableau.
- Dates affichées : `AAAA-MM-JJ HH:MM`, heure de `America/Toronto`.
- `use_container_width=True` → `width="stretch"`.
- Vérification visuelle hors ligne uniquement (`scripts/run_app_offline.py`), aucune consommation Databricks.
- Déploiement (`deploy_vigie.py app-release` puis `app-deploy`) seulement avec l'accord explicite du user.

## Review Focus

1. Une compagnie sans aucune ligne publiée pour le trimestre (ex. Aviva en dommages) : sa colonne entière reste présente, en N/A, et le tableau garde quatre colonnes. → test dans la tâche 1.
2. Une alerte critique du monitor alors que la barre latérale est fermée : elle apparaît sous l'en-tête, avant le comparatif. → test dans la tâche 2.
3. Un horodatage reçu en chaîne avec microsecondes et fuseau (`2026-12-20 11:16:03.463908+00:00`) ou en `datetime` naïf : affiché `2026-12-20 06:16` (Toronto) sans exception ; valeur absente → `—`. → test dans la tâche 2.
4. Paramètre d'URL d'univers inconnu ou absent (`?univers=xyz`) : l'App ouvre l'assurance vie sans erreur. → test dans la tâche 3.
5. Écran de téléphone (390 px) : le comparatif défile horizontalement dans son cadre sans faire déborder la page. → vérification visuelle dans la tâche 5.

---

### Task 1: Tableau comparatif transposé commun aux deux univers

**Files:**
- Modify: `apps/gold_viewer/shared_ui.py`, `apps/gold_viewer/comparison_table.py`, `apps/gold_viewer/pnc_view.py`, `apps/gold_viewer/style.css`
- Create: `tests/fixtures/comparison_cells.json`
- Test: `tests/test_comparison_table.py`, `tests/test_slice18_shared_ui.py`

**Interfaces:**
- Produces:
  - `shared_ui.company_columns_table(company_ids: list[str], rows: list[tuple[str, str | None, list[str]]], heading_suffix: dict[str, str] | None = None) -> str` — `rows` = (libellé, aide, cellules `<td>` déjà rendues, une par compagnie, dans l'ordre de `company_ids`). En-tête : une `<th scope='col'>` par compagnie (nom de marque, suffixe optionnel comme `MFC.2026-Q3`, bordure haute à la couleur de marque via `--company-colour`) ; chaque ligne commence par `<th scope='row'>` libellé avec `title` = aide.
  - `comparison_table.life_cells(all_rows) -> dict[str, list[str]]` — libellé d'indicateur → 4 cellules (MFC, SLF, GWO, IAG), produites par les fonctions de cellule actuelles (`value_cell`, `empty_cell`, `delta_badge`, `_delta`).
  - `comparison_html(all_rows) -> str` garde son nom et sa signature, rendu transposé.
  - `pnc_view.pnc_cells(period, published_rows, all_rows) -> dict[str, list[str]]` — lignes de méta (`Périmètre`, `Clôture`, `Calendrier`) puis indicateurs, 4 cellules (IFC, AV, TD, DFY) ; `pnc_comparison_html(period, published_rows, all_rows)` garde sa signature, rendu transposé. Lève toujours `ValueError` sur des clôtures publiées contradictoires.

- [ ] **Step 1: Figer les cellules actuelles (caractérisation).** Avec le code actuel, sur un jeu de lignes couvrant les 6 indicateurs vie (dont variante `solvency_ratio`/`assets_under_administration`, une variation `up`, une `down`, une variation non annuelle → N/A, une compagnie vide) et les indicateurs P&C (dont AV sans ligne, TD fiscal), extraire chaque cellule `(compagnie, libellé) → texte de la <td>` de `comparison_html` et `pnc_comparison_html`, et l'écrire dans `tests/fixtures/comparison_cells.json` avec les lignes d'entrée.
- [ ] **Step 2: Écrire les tests qui échouent** dans `tests/test_comparison_table.py` :

```python
def test_transposed_life_table_keeps_every_cell(cells_fixture):
    html = comparison_html(cells_fixture["life_rows"])
    assert parse_cells(html, orientation="columns") == cells_fixture["life_cells"]

def test_transposed_pnc_table_keeps_every_cell_and_meta_rows(cells_fixture):
    html = pnc_comparison_html("2026-Q3", cells_fixture["pnc_published"], cells_fixture["pnc_all"])
    assert parse_cells(html, orientation="columns") == cells_fixture["pnc_cells"]
    assert [label for label, *_ in row_labels(html)][:3] == ["Périmètre", "Clôture", "Calendrier"]

def test_company_without_rows_keeps_its_column_in_na():
    html = comparison_html({"MFC": [], "SLF": [], "GWO": [], "IAG": []})
    assert html.count("<th scope='col'") == 5          # coin + 4 compagnies
    assert html.count("comparison-empty") == 6 * 4
```

`parse_cells`/`row_labels` : petits utilitaires de test (`html.parser`) qui lisent `(compagnie, libellé) → texte` selon l'orientation.
- [ ] **Step 3: Vérifier l'échec**: `python -m pytest tests/test_comparison_table.py -q` → FAIL (orientation encore par compagnie).
- [ ] **Step 4: Implémenter** `company_columns_table`, `life_cells`, `pnc_cells`, et réécrire `comparison_html` / `pnc_comparison_html` dessus. CSS : retirer `min-width: 1050px` de `.comparison-table` (garder `overflow-x: auto` sur `.comparison-wrap`), `thead th` avec `border-top: 4px solid var(--company-colour)`, première colonne (libellés) en `position: sticky; left: 0`.
- [ ] **Step 5: Adapter** les assertions d'orientation de `test_slice18_shared_ui.py::test_life_table_keeps_brand_and_structure` et `::test_pnc_table_uses_shared_system_and_keeps_meta_columns` (marque et méta toujours présentes, désormais en colonnes / premières lignes).
- [ ] **Step 6: Gate**: `python -m pytest -m "not databricks_connect and not databricks_runtime" -q` → PASS.
- [ ] **Step 7: Commit** `feat(app): comparatif transposé, une colonne par compagnie`.

### Task 2: En-tête compact, voyant d'état, alertes visibles, dates lisibles

**Files:**
- Modify: `apps/gold_viewer/shared_ui.py`, `apps/gold_viewer/source_status.py`, `apps/gold_viewer/style.css`
- Test: `tests/test_slice18_shared_ui.py`, `tests/test_source_status.py`

**Interfaces:**
- Produces:
  - `source_status.format_time(value) -> str` : même nom, désormais en heure de Toronto (`zoneinfo.ZoneInfo("America/Toronto")`) ; accepte `datetime` (naïf = UTC), chaîne ISO avec ou sans microsecondes/fuseau ; `None`/`""` → `"—"` ; chaîne illisible → renvoyée telle quelle.
  - `source_status.status_summary(rows: Iterable[SourceRow], alerts: Iterable[SourceRow]) -> tuple[str, str]` : `(niveau, texte)` ; niveau = `worst_level` de tout ; texte = `"Données à jour"` si `ok`, sinon `"{n} source(s) à vérifier"` / `"{n} alerte(s) critique(s)"` (alertes prioritaires).
  - `shared_ui.compact_header_html(universe: str, period: str | None, level: str, status_text: str) -> str` : une ligne `<header class='vigie-bar'>` : « Vigie · {universe} », chip trimestre (`T3 2026` à partir de `2026-Q3`, `N/A` si absent), pastille `status-{level}` + texte écrit (jamais la couleur seule).
  - `source_status.render_critical_alerts(st, alerts: list[SourceRow]) -> None` : un `st.error` par alerte, texte `"{name} : {text}"` ; rien si vide.
  - `source_status.render_sidebar(st, sections, alerts)` : même signature, version compacte (titre de section + valeur `n / 4`, puis une puce par source avec nom et état, **sans** `row.text`).
  - `source_status.render_source_status(st, sections, alerts) -> None` : le contenu complet actuel (texte des sources, captions, alertes), dans la zone principale.

- [ ] **Step 1: Tests qui échouent**

```python
def test_format_time_is_toronto_minute_precision():
    assert format_time("2026-12-20 11:16:03.463908+00:00") == "2026-12-20 06:16"
    assert format_time(datetime(2026, 7, 1, 12, 0)) == "2026-07-01 08:00"   # naïf = UTC, heure d'été
    assert format_time(None) == "—"

def test_status_summary_puts_critical_alerts_first():
    ok = [SourceRow("MFC", "ok", "")]
    assert status_summary(ok, []) == ("ok", "Données à jour")
    assert status_summary(ok + [SourceRow("SLF", "warn", "x")], []) == ("warn", "1 source(s) à vérifier")
    assert status_summary(ok, [SourceRow("TD", "error", "KPI non publiés")]) == ("error", "1 alerte(s) critique(s)")

def test_compact_header_writes_period_and_status_in_text():
    html = compact_header_html("Assurance vie", "2026-Q3", "warn", "1 source(s) à vérifier")
    assert "T3 2026" in html and "status-warn" in html and "1 source(s) à vérifier" in html
    assert "vigie-header" not in html                                   # plus de grand bandeau

def test_compact_sidebar_has_no_sentences_and_full_status_has_them():
    rows = [SourceRow("MFC", "ok", "2026-Q3 · à jour · collecté 2026-12-20 11:16")]
    compact, full = Recorder(), Recorder()
    render_sidebar(compact, [SidebarSection("Finance", "4 / 4", None, rows)], [])
    render_source_status(full, [SidebarSection("Finance", "4 / 4", None, rows)], [])
    assert "collecté" not in compact.text and "collecté" in full.text

def test_critical_alerts_are_rendered_as_errors():
    view = Recorder()
    render_critical_alerts(view, [SourceRow("TD", "error", "2026-Q4: KPI P&C non publiés")])
    assert view.errors == ["TD : 2026-Q4: KPI P&C non publiés"]
```

`Recorder` : stub minimal (comme `View` de `test_pnc_view.py`) qui accumule `markdown`/`caption`/`metric` dans `.text` et `error` dans `.errors`.
- [ ] **Step 2: Vérifier l'échec**: `python -m pytest tests/test_source_status.py tests/test_slice18_shared_ui.py -q` → FAIL.
- [ ] **Step 3: Implémenter** les fonctions ci-dessus ; CSS `.vigie-bar` (une ligne, fond blanc, bordure basse, hauteur ≤ 56 px) et `.status-ok/.status-warn/.status-error` (réutiliser les couleurs `.source-*`). `vigie_header` reste pour l'instant (supprimé en tâche 4).
- [ ] **Step 4: Gate** → PASS. **Step 5: Commit** `feat(app): en-tête compact, voyant d'état, dates à l'heure de Toronto`.

### Task 3: Page vie réorganisée

**Files:**
- Modify: `apps/gold_viewer/app.py`
- Create: `apps/gold_viewer/life_view.py` (rendus extraits d'`app.py` : chat et actualités vie)
- Test: `tests/test_life_view.py`

**Interfaces:**
- Consumes: tâche 1 (`comparison_html`), tâche 2 (`compact_header_html`, `status_summary`, `render_critical_alerts`, `render_sidebar`, `render_source_status`, `format_time`).
- Produces:
  - `life_view.universe_from_query(params: Mapping[str, str]) -> str` : `"Assurance de dommages"` si `params.get("univers") == "dommages"`, sinon `"Assurance vie"`.
  - `life_view.render_life_news(st, articles: list[dict], key_prefix: str) -> None` : le bloc actualités actuel d'`app.py` (facettes Type/Source/Catégorie, 20 articles, liens), déplacé tel quel ; dates via `display_value` inchangé.
  - `life_view.render_life_chat(st, context_builder: Callable[[], dict], ask_fn) -> None` : le bloc chat actuel d'`app.py` déplacé tel quel (exemples, historique de session, réponse déterministe puis modèle, repli), `use_container_width` → `width="stretch"`.
  - `life_view.company_cards(st, rows: list[dict], period: str | None) -> None` : une rangée de `st.metric` (un par entrée de `comparison_table.METRICS`), valeur via `display_number`/N/A, `delta` = variation annuelle seulement si légitime (même règle qu'aujourd'hui), sinon pas de delta.

- [ ] **Step 1: Tests qui échouent** (`tests/test_life_view.py`) :

```python
def test_universe_defaults_to_life_for_unknown_or_missing_param():
    assert universe_from_query({}) == "Assurance vie"
    assert universe_from_query({"univers": "xyz"}) == "Assurance vie"
    assert universe_from_query({"univers": "dommages"}) == "Assurance de dommages"

def test_company_cards_show_na_and_only_legitimate_deltas():
    view = Recorder()
    company_cards(view, [{"metric_id": "core_earnings", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3",
                          "current_value": 1.32, "change_pct": 0.08}], "2026-Q3")
    assert ("Résultat des activités de base", display_number(1.32), display_percentage(0.08)) in view.metrics
    assert ("Résultat net", "N/A", None) in view.metrics
```
- [ ] **Step 2: Vérifier l'échec** → FAIL (module absent).
- [ ] **Step 3: Implémenter** `life_view.py`, puis réorganiser `app.py` :
  - `st.set_page_config(..., initial_sidebar_state="collapsed")` ;
  - univers : `st.segmented_control` (« Assurance vie », « Assurance de dommages »), valeur initiale `universe_from_query(st.query_params)`, et `st.query_params["univers"]` mis à jour (`vie`/`dommages`) ;
  - ordre de la page vie : `compact_header_html` → `render_critical_alerts` → `comparison_html(current_rows)` → **une** caption qui fusionne les deux mentions actuelles → `st.tabs(["Historique", "Par compagnie", "Actualités", "Questionner la Vigie", "État des sources"])` ;
  - Historique : bloc actuel inchangé (`width="stretch"`) ; Par compagnie : sous-onglets actuels, `st.info(narrative)` remplacé par `company_cards`, dates via `format_time` ; Actualités : `render_life_news` sur les articles des quatre compagnies ; Questionner la Vigie : `render_life_chat` ; État des sources : `render_source_status` ;
  - `render_sidebar` compact conservé ; dates de la barre via `format_time`.
- [ ] **Step 4: Gate** + `python scripts/run_app_offline.py <instantané> --check` → `life exceptions: []`.
- [ ] **Step 5: Commit** `feat(app): page vie, comparatif d'abord et onglets`.

### Task 4: Page dommages réorganisée sur le même gabarit

**Files:**
- Modify: `apps/gold_viewer/pnc_view.py`, `apps/gold_viewer/app.py` (appel), `apps/gold_viewer/shared_ui.py` (retrait de `vigie_header` s'il n'a plus d'appelant), `apps/gold_viewer/style.css` (retrait `.vigie-header`)
- Test: `tests/test_pnc_view.py`

**Interfaces:**
- Consumes: tâches 1 à 3.
- Produces: `render_pnc_page(st, published_rows=(), operations_alerts=(), acquisition=None, news=None, half_years=())` — même signature ; ordre : en-tête compact → alertes critiques → une ligne période/clôtures (avertissement de clôtures différentes conservé en `st.warning`) → `pnc_comparison_html` → mentions (non-IFRS, Aviva) → onglets `["Historique", "Par compagnie", "Actualités", "Questionner la Vigie", "État des sources"]` ; « Périmètres et périodes » dans un `st.expander` sous le comparatif ; boutons « Rapport officiel — … » dans l'onglet Par compagnie.

- [ ] **Step 1: Test qui échoue** : mettre à jour `test_pnc_page_has_source_sidebar_and_summary_history_tabs` → `view.tab_labels[0] == ["Historique", "Par compagnie", "Actualités", "Questionner la Vigie", "État des sources"]`, sous-onglets `["IFC", "AV", "TD", "DFY"]` toujours présents, comparatif rendu **avant** le premier appel à `tabs` (le stub enregistre l'ordre des appels), alerte critique passée en `operations_alerts` rendue en `error` avant le comparatif.
- [ ] **Step 2: Vérifier l'échec**. **Step 3: Implémenter**. **Step 4: Gate** + `--check` → `P&C exceptions: []`. **Step 5: Commit** `feat(app): page dommages sur le gabarit commun`.

### Task 5: Finitions et validation visuelle

**Files:**
- Create: `apps/gold_viewer/.streamlit/config.toml` (`[client] toolbarMode = "minimal"`), `scripts/capture_app.py` (captures Playwright du mode hors ligne)
- Modify: `docs/PROJECT_HANDOFF.md` (section App), `docs/RUNBOOKS.md` §9 bis si l'usage du mode hors ligne change

**Interfaces:**
- Produces: `python scripts/capture_app.py <instantané> <dossier>` : lance l'App hors ligne, capture vie et dommages à 1440×900, 1280×720 et 390×844, et échoue (code 1) si, à 1280×720, le bas du comparatif dépasse la hauteur de la fenêtre au chargement ou si `.comparison-wrap` déborde (`scrollWidth > clientWidth`) à 1280 px.

- [ ] **Step 1: Écrire `capture_app.py`** et le lancer sur l'instantané du 2026-12-20 → 6 captures + 2 vérifications au vert.
- [ ] **Step 2: Grep** : aucun `use_container_width` dans `apps/gold_viewer/` ; aucun horodatage brut (`observed_at']}`, `fetched_at']}` interpolé sans `format_time`).
- [ ] **Step 3: Gate** + `--check` des deux univers.
- [ ] **Step 4: Commit** `chore(app): captures hors ligne, barre d'outils minimale`, puis PR (corps : captures avant/après, critères d'acceptation 1 à 7 du spec cochés), fusion après CI verte.
- [ ] **Step 5: Demander au user** l'accord de déploiement ; avec son accord seulement : `deploy_vigie.py app-release --apply` puis `app-deploy --release <empreinte> --apply` (App démarrée), vérifier RUNNING/ACTIVE, commiter `deploy/app/` et le retour arrière.
