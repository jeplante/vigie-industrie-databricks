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
         "current_value": 1.32, "change_pct": 0.08},
        {"metric_id": "core_eps", "current_period_id": "2026-Q3", "previous_period_id": "2026-Q2",  # not YoY
         "current_value": 1.48, "change_pct": 0.05},
    ], "2026-Q3")
    assert ("Résultat des activités de base", display_number(1.32), display_percentage(0.08)) in view.metrics
    assert ("BPA activités de base", display_number(1.48), None) in view.metrics
    assert ("Résultat net", "N/A", None) in view.metrics
    assert len(view.metrics) == 6
