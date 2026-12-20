from apps.gold_viewer.comparison_table import comparison_html, expected_yoy_period, latest_quarter_period, rows_for_period


def test_comparison_table_renders_value_period_delta_and_empty_cell():
    html = comparison_html({"MFC": [{"metric_id": "core_eps", "current_period_id": "2026-Q2", "previous_period_id": "2025-Q2", "current_value": 1.09, "change_pct": 0.147, "direction": "up"}], "SLF": [], "GWO": [], "IAG": []})
    assert "Manuvie" in html
    assert "1.09 $" in html
    assert "2026-Q2" in html
    assert "▲ +14.7 %" in html
    assert "vs 2025-Q2" in html
    assert "comparison-empty" in html
    assert "N/A" in html
    assert "Bénéfice de base par action" in html


def test_comparison_table_uses_asset_and_solvency_metric_variants():
    html = comparison_html({"IAG": [{"metric_id": "solvency_ratio", "current_period_id": "2026-Q2", "previous_period_id": "2025-Q2", "current_value": 137, "change_value": -1, "direction": "down"}, {"metric_id": "assets_under_administration", "current_period_id": "2026-Q2", "previous_period_id": "2025-Q2", "current_value": 374, "change_pct": 0.36, "direction": "up"}], "MFC": [], "SLF": [], "GWO": []})
    assert "137.0 %" in html
    assert "▼ -1.0 pp" in html
    assert "374 G$" in html


def test_latest_quarter_excludes_annual_and_period_filter_does_not_backfill():
    rows = {
        "MFC": [{"metric_id": "core_eps", "current_period_id": "2026-Q2"}],
        "IAG": [{"metric_id": "assets_under_management", "current_period_id": "2026-AN"}],
        "GWO": [{"metric_id": "core_earnings", "current_period_id": "2023-Q1"}],
    }
    assert latest_quarter_period(rows, ["2026-Q1"]) == "2026-Q2"
    filtered = rows_for_period(rows, "2026-Q2")
    assert filtered["MFC"]
    assert filtered["IAG"] == []
    assert filtered["GWO"] == []
    assert expected_yoy_period("2026-Q2") == "2025-Q2"


def test_delta_is_suppressed_when_previous_available_period_is_not_yoy():
    html = comparison_html({"MFC": [{"metric_id": "core_eps", "current_period_id": "2026-Q2", "previous_period_id": "2025-Q4", "current_value": 1.09, "change_pct": -0.74, "direction": "down"}]})
    assert "▼ -74.0 %" not in html
    assert "N/A" in html
    assert "vs 2025-Q2" in html


# --- 2026-12-20 redesign: one column per company, cells unchanged -----------------------------------
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))
from comparison_cells import parse_cells, row_labels  # noqa: E402


@pytest.fixture
def cells_fixture():
    # Frozen from the pre-redesign tables (one row per company) on 2026-12-20.
    return json.loads((Path(__file__).parent / "fixtures" / "comparison_cells.json").read_text(encoding="utf-8"))


def test_transposed_life_table_keeps_every_cell(cells_fixture):
    html = comparison_html(cells_fixture["life_rows"])
    assert parse_cells(html, orientation="columns") == cells_fixture["life_cells"]


def test_transposed_pnc_table_keeps_every_cell_and_meta_rows(cells_fixture):
    from pnc_view import pnc_comparison_html
    html = pnc_comparison_html("2026-Q3", cells_fixture["pnc_published"], cells_fixture["pnc_all"])
    meta = ("Périmètre", "Clôture", "Calendrier")
    expected = {company: {label: text for label, text in cells.items() if label not in meta}
                for company, cells in cells_fixture["pnc_cells"].items()}
    assert parse_cells(html, orientation="columns") == expected
    assert row_labels(html)[0] == "Produits d’assurance"
    # scope, closing date and calendar now sit under each issuer's name, unchanged
    heading = {company: f"{cells['Périmètre']} · {cells['Clôture']} · {cells['Calendrier']}"
               for company, cells in cells_fixture["pnc_cells"].items()}
    for text in heading.values():
        assert text in html


def test_company_without_rows_keeps_its_column_in_na():
    html = comparison_html({"MFC": [], "SLF": [], "GWO": [], "IAG": []})
    assert html.count("<th scope='col'") == 5          # corner + 4 companies
    assert html.count("comparison-empty") == 6 * 4
