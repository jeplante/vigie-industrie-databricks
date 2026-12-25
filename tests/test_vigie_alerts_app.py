import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from comparison_table import comparison_html, rows_for_period, withheld_rows  # noqa: E402
from source_status import render_movement_alerts  # noqa: E402

METRIC = "assets_under_administration"
ROWS = {"IAG": [
    dict(company_id="IAG", metric_id=METRIC, current_period_id="2025-Q3", current_value=289.0),
    dict(company_id="IAG", metric_id="net_income", current_period_id="2025-Q4", current_value=0.25)]}
BLOCKED = dict(kind="valeur_bloquee", universe="vie", company_id="IAG", period_id="2025-Q4", message="m",
               details_json=json.dumps([{"metric_id": METRIC, "value": 3.8}]))


def test_a_withheld_value_leaves_the_last_reliable_one_with_its_own_quarter():
    withheld = withheld_rows(ROWS, [BLOCKED], "2025-Q4")
    page = comparison_html(rows_for_period(ROWS, "2025-Q4"), withheld=withheld)
    assert "289" in page and "2025-Q3, nouveau trimestre en vérification" in page and "3,8" not in page


def test_without_a_withheld_value_an_older_quarter_is_never_shown():
    assert withheld_rows(ROWS, [], "2025-Q4") == {}
    assert withheld_rows(ROWS, [BLOCKED], "2026-Q1") == {}
    assert "289" not in comparison_html(rows_for_period(ROWS, "2025-Q4"))


def test_each_page_shows_its_own_movements_only():
    shown = []
    st = type("St", (), {"markdown": staticmethod(lambda html, unsafe_allow_html: shown.append(html))})
    movement = dict(kind="ecart", universe="dommages", message="résultat < 0 & en baisse")
    render_movement_alerts(st, [movement, dict(movement, universe="vie"), BLOCKED], "dommages")
    assert shown == ["<div class='movement-alert' role='status'>résultat &lt; 0 &amp; en baisse</div>"]
