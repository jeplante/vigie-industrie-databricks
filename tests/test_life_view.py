"""2026-12-20 redesign of the life page: universe memory, company cards, relocated news and chat."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from display import display_number, display_percentage  # noqa: E402
from life_view import company_cards, universe_from_query  # noqa: E402


class Recorder:
    def __init__(self):
        self.metrics = []

    def columns(self, spec):
        return [self] * (spec if isinstance(spec, int) else len(spec))

    def metric(self, label, value, delta=None, **kwargs):
        self.metrics.append((label, value, delta))

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def test_universe_defaults_to_life_for_unknown_or_missing_param():
    assert universe_from_query({}) == "Assurance vie"
    assert universe_from_query({"univers": "xyz"}) == "Assurance vie"
    assert universe_from_query({"univers": "dommages"}) == "Assurance de dommages"


def test_company_cards_show_na_and_only_legitimate_deltas():
    view = Recorder()
    company_cards(view, [
        {"metric_id": "core_earnings", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3",
         "current_value": 1.32, "change_pct": 0.08, "direction": "up"},
        {"metric_id": "core_eps", "current_period_id": "2026-Q3", "previous_period_id": "2026-Q2",  # not YoY
         "current_value": 1.48, "change_pct": 0.05, "direction": "up"},
    ], "2026-Q3")
    assert ("Résultat des activités de base", display_number(1.32), "+8.0 %") in view.metrics
    assert ("BPA activités de base", display_number(1.48), None) in view.metrics
    assert ("Résultat net", "N/A", None) in view.metrics
    assert len(view.metrics) == 6


def test_clicking_the_selected_universe_keeps_it():
    from life_view import LIFE, PNC, chosen_universe
    assert chosen_universe(None, PNC) == PNC          # segmented control deselected: stay where you were
    assert chosen_universe(LIFE, PNC) == LIFE
    assert chosen_universe(None, None) == LIFE


def test_ratio_cards_show_the_same_delta_as_the_comparison():
    view = Recorder()
    company_cards(view, [{"metric_id": "licat_ratio", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3",
                          "current_value": 142.0, "change_value": -12.0, "direction": "down"}], "2026-Q3")
    assert ("Ratio LICAT / solvabilité", display_number(142.0), "-12.0 pp") in view.metrics  # same as the table, arrow drawn by Streamlit


def test_life_news_keeps_the_sector_media_disclaimer():
    view = NewsRecorder()
    from life_view import render_life_news
    render_life_news(view, [], "all")
    assert any("ne modifient jamais les KPI publiés" in caption for caption in view.captions)


class NewsRecorder(Recorder):
    def __init__(self):
        super().__init__()
        self.captions = []

    def caption(self, message):
        self.captions.append(message)


def test_basis_is_kept_in_the_url_and_survives_a_second_click():
    from comparison_table import QUARTER, YEAR_TO_DATE
    from life_view import basis_from_query, chosen_basis
    assert basis_from_query({"base": "cumul"}) == YEAR_TO_DATE
    assert basis_from_query({}) == QUARTER
    assert chosen_basis(None, YEAR_TO_DATE) == YEAR_TO_DATE
    assert chosen_basis(QUARTER, YEAR_TO_DATE) == QUARTER
    assert chosen_basis(None, None) == QUARTER


def test_history_selector_shows_french_labels():
    from comparison_table import metric_label
    assert metric_label("core_earnings") == "Résultat des activités de base"
    assert metric_label("licat_ratio") == "Ratio LICAT"
    assert metric_label("assets_under_management") == "Actifs sous gestion"
    assert metric_label("unknown_metric") == "unknown_metric"


def test_company_table_follows_the_year_to_date_basis():
    from comparison_table import QUARTER, YEAR_TO_DATE
    from life_view import company_table
    rows = [
        {"metric_id": "core_earnings", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 5.8, "change_pct": 0.0545, "direction": "up"},
        {"metric_id": "licat_ratio", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 136.0, "change_value": -2.0, "direction": "down"},
    ]
    ytd = {line["Indicateur"]: line for line in company_table(rows, "2026-Q3", YEAR_TO_DATE)}
    assert ytd["Résultat des activités de base"]["Période"] == "T1–T3 2026"
    assert ytd["Résultat des activités de base"]["Comparaison"] == "vs T1–T3 2025"
    assert ytd["Résultat des activités de base"]["Variation annuelle"] == "+5.5 %"
    assert ytd["BPA activités de base"]["Valeur"] == "N/A"
    assert ytd["Ratio LICAT / solvabilité"]["Période"] == "2026-Q3"
    assert ytd["Ratio LICAT / solvabilité"]["Variation annuelle"] == "-2.0 pp"
    quarter = {line["Indicateur"]: line for line in company_table(rows, "2026-Q3", QUARTER)}
    assert quarter["Résultat des activités de base"]["Période"] == "2026-Q3"
    assert quarter["Résultat des activités de base"]["Comparaison"] == "vs 2025-Q3"
