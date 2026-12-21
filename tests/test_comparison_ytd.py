"""Quarter / year-to-date switch of the life comparison (2026-12-21)."""
from __future__ import annotations

import pytest

from apps.gold_viewer.comparison_table import (
    QUARTER,
    YEAR_TO_DATE,
    comparison_html,
    year_to_date_rows,
    year_to_date_total,
    ytd_label,
)
from tests.comparison_cells import parse_cells


def _history(company, metric, values):
    return [{"company_id": company, "metric_id": metric, "period_id": period, "value": value} for period, value in values.items()]


HISTORY = {
    "core_earnings": _history("MFC", "core_earnings", {"2025-Q1": 1.8, "2025-Q2": 1.7, "2025-Q3": 2.0, "2026-Q1": 1.8, "2026-Q2": 1.9, "2026-Q3": 2.1})
    + _history("SLF", "core_earnings", {"2025-Q1": 1.0, "2025-Q3": 1.0, "2026-Q1": 1.1, "2026-Q2": 1.1, "2026-Q3": 1.1}),
    "net_income": _history("MFC", "net_income", {"2025-Q1": 0.5, "2025-Q2": 1.8, "2025-Q3": 1.8, "2026-Q1": 1.1, "2026-Q2": 2.1, "2026-Q3": 1.4}),
}
CURRENT = {
    "MFC": [
        {"metric_id": "core_eps", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 1.24, "change_pct": 0.069, "direction": "up"},
        {"metric_id": "core_earnings", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 2.1, "change_pct": 0.05, "direction": "up"},
        {"metric_id": "net_income", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 1.4, "change_pct": -0.222, "direction": "down"},
        {"metric_id": "licat_ratio", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 136.0, "change_value": -2.0, "direction": "down"},
        {"metric_id": "core_roe", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 17.8, "change_value": -0.3, "direction": "down"},
    ],
    "SLF": [
        {"metric_id": "core_earnings", "current_period_id": "2026-Q3", "previous_period_id": "2025-Q3", "current_value": 1.1, "change_pct": 0.1, "direction": "up"},
    ],
    "GWO": [],
    "IAG": [],
}


def test_year_to_date_sums_the_quarters_of_the_year():
    assert year_to_date_total(HISTORY["core_earnings"], "MFC", "core_earnings", "2026-Q3") == pytest.approx(5.8)
    assert year_to_date_total(HISTORY["core_earnings"], "MFC", "core_earnings", "2025-Q3") == pytest.approx(5.5)


def test_year_to_date_is_missing_when_a_quarter_is_missing():
    assert year_to_date_total(HISTORY["core_earnings"], "SLF", "core_earnings", "2025-Q3") is None


def test_ytd_label_names_the_quarters_covered():
    assert ytd_label("2026-Q3") == "T1–T3 2026"
    assert ytd_label("2026-Q1") == "T1 2026"


def test_year_to_date_comparison_sums_earnings_and_hides_non_additive_ratios():
    cells = parse_cells(comparison_html(year_to_date_rows(CURRENT, HISTORY, "2026-Q3"), basis=YEAR_TO_DATE), "columns")
    mfc = cells["MFC"]
    assert mfc["Résultat des activités de base"].startswith("5.800 G$")
    assert "+5.5 %" in mfc["Résultat des activités de base"]
    assert "vs T1–T3 2025" in mfc["Résultat des activités de base"]
    assert mfc["Résultat net"].startswith("4.600 G$")
    assert "+12.2 %" in mfc["Résultat net"]
    assert mfc["BPA activités de base"] == "N/A"
    assert mfc["Rendement des capitaux propres de base"] == "N/A"
    assert mfc["Ratio LICAT / solvabilité"].startswith("136.0 %")
    # A missing prior-year quarter leaves the total but no variation.
    assert cells["SLF"]["Résultat des activités de base"].startswith("3.300 G$")
    assert "N/A" in cells["SLF"]["Résultat des activités de base"]


def test_quarter_basis_is_unchanged():
    assert comparison_html(CURRENT) == comparison_html(CURRENT, basis=QUARTER)
