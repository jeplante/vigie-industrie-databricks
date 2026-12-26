from datetime import UTC, datetime
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from pnc_data import current_pnc_rows, pnc_year_to_date  # noqa: E402
from pnc_view import pnc_comparison_html, pnc_company_table  # noqa: E402
from vigie_databricks.operations_monitor import evaluate_pnc  # noqa: E402
from vigie_databricks.pnc_year_to_date import STATUS, build_rows, extract_year_to_date, missing_reports  # noqa: E402

DFY = ("Consolidated Results (in millions of dollars, except as otherwise noted) Q3 2026 Q3 2025 Change 2026 YTD 2025 YTD Change "
       "Insurance revenue 1,801.2 1,183.6 52.2% 5,418.8 3,457.6 56.7% Claims ratio 1 71.9% 60.2% 11.7 pts 66.2% 62.5% 3.7 pts "
       "Expense ratio 1 28.7% 29.2% (0.5) pts 29.7% 29.7% - pts Combined ratio 1 100.6% 89.4% 11.2 pts 95.9% 92.2% 3.7 pts")
IFC = ("Consolidated Highlights (in millions of Canadian dollars except as otherwise noted) Q4-2025 Q4-2024 Change 2025 2024 Change "
       "Combined ratio 1 85.9 % 86.5 % (0.6) pts 88.2 % 92.2 % (4.0) pts")
RATIOS = {"combined_ratio": ([92.9, 93.9, 100.6], [94.5, 92.9, 89.4]), "claims_ratio": ([62.4, 64.2, 71.9], [64.2, 63.2, 60.2]),
          "expense_ratio": ([30.5, 29.7, 28.7], [30.3, 29.7, 29.2])}
CLOSE = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}


def row(company, metric, period, value, **extra):
    ratio = metric.endswith("ratio")
    return {"observation_id": f"{company}-{period}-{metric}", "company_id": company, "metric_id": metric, "period_id": period, "value": value,
            "unit": "PERCENT" if ratio else "CAD_BILLION", "period_end": f"{period[:4]}-{CLOSE[int(period[-1])]}", "calendar_basis": "calendar",
            "validation_status": "validated_quarterly", "source_url": "https://e/r", "source_document_hash": "h", **extra}


def definity():
    return [row("DFY", metric, f"{year}-Q{quarter}", value) for metric, both in RATIOS.items()
            for year, values in zip((2026, 2025), both) for quarter, value in enumerate(values, 1)]


def test_both_years_are_read_and_a_footnote_mark_is_not_a_digit():
    assert extract_year_to_date("DFY", DFY, "2026-Q3")["combined_ratio"][:4] == (100.6, 89.4, 95.9, 92.2)
    assert extract_year_to_date("IFC", IFC, "2025-Q4")["combined_ratio"][:4] == (85.9, 86.5, 88.2, 92.2)


def test_another_quarter_or_a_first_quarter_table_gives_nothing():
    assert extract_year_to_date("DFY", DFY, "2026-Q2") == {}
    assert extract_year_to_date("DFY", DFY.replace("2026 YTD 2025 YTD Change", ""), "2026-Q3") == {}


def test_rows_have_their_own_status_and_label_and_are_built_once():
    rows, decisions = build_rows(definity(), lambda report: DFY)
    assert {item["decision"] for item in decisions} == {"accepted"} and len(rows) == 6
    assert {item["validation_status"] for item in rows} == {STATUS}
    assert {item["period_id"] for item in rows} == {"2026-Q3-YTD", "2025-Q3-YTD"}
    assert missing_reports(definity() + rows) == []
    first = [item for item in definity() if item["period_id"] in ("2026-Q1", "2025-Q1")]
    assert missing_reports(first) == []  # in Q1 the cumulative ratio is the quarter's


def test_a_cumulative_ratio_outside_its_quarters_is_rejected():
    rows, decisions = build_rows(definity(), lambda report: DFY.replace("95.9%", "101.9%"))
    assert "DFY-2026-Q3-YTD-combined_ratio" not in {item["observation_id"] for item in rows}
    assert any("outside_its_quarters" in str(item["reason"]) for item in decisions)


def test_an_unreadable_report_is_a_rejection_not_a_crash():
    def fail(report):
        raise OSError
    assert build_rows(definity(), fail)[1][0]["reason"] == "read_failed: OSError"


def test_the_monitor_and_the_quarterly_page_ignore_cumulative_rows():
    rows, _ = build_rows(definity(), lambda report: DFY)
    now = datetime(2026, 12, 26, tzinfo=UTC)
    assert evaluate_pnc(definity() + rows, [], now=now) == evaluate_pnc(definity(), [], now=now)
    assert current_pnc_rows(definity() + rows) == current_pnc_rows(definity())


def td(period, value, close):
    return row("TD", "net_income", period, value, calendar_basis="fiscal", period_end=close)


TD = [td("2026-Q1", .183, "2026-01-31"), td("2026-Q2", .279, "2026-04-30"), td("2026-Q3", .188, "2026-07-31"), td("2026-Q4", .139, "2026-10-31"),
      td("2025-Q2", .227, "2025-04-30"), td("2025-Q3", .182, "2025-07-31"), td("2025-Q4", .142, "2025-10-31")]
INTACT = [row("IFC", "net_income", f"{year}-Q{quarter}", value) for year, values in ((2026, (.752, .72, .562)), (2025, (.676, .867, .861)))
          for quarter, value in enumerate(values, 1)] + [row("IFC", "combined_ratio", "2026-Q3", 94.0)]
CUMULATIVE = [dict(company_id="IFC", metric_id="combined_ratio", period_id="2026-Q3-YTD", value=93.4),
              dict(company_id="IFC", metric_id="combined_ratio", period_id="2025-Q3-YTD", value=89.0)]


def test_year_to_date_covers_the_same_length_for_every_issuer():
    rows = TD + INTACT
    period, shown = current_pnc_rows(rows)
    current, previous = pnc_year_to_date(period, shown, rows, CUMULATIVE)
    values = {(item["company_id"], item["metric_id"]): item["value"] for item in current}
    assert values["IFC", "net_income"] == pytest.approx(2.034)  # the issuer's own year-to-date figure
    assert values["TD", "net_income"] == pytest.approx(.606)  # February to October, not the twelve fiscal months
    assert values["IFC", "combined_ratio"] == 93.4  # published, never an average of quarters
    page = pnc_comparison_html(period, current, previous, 3)
    assert "TD.9 mois à T4 2026" in page and "IFC.T1–T3 2026" in page and "vs 9 mois à T4 2025" in page
    assert "+10.0 %" in page and "+4.4 pp" in page
    line = next(item for item in pnc_company_table([item for item in current if item["company_id"] == "TD"], previous, period, 3)
                if item["Indicateur"] == "Résultat net")
    assert line["Période"] == "9 mois à T4 2026" and line["Comparaison"] == "vs 9 mois à T4 2025"


def test_a_missing_quarter_or_cumulative_ratio_is_not_shown():
    rows = [item for item in TD + INTACT if item["period_id"] != "2026-Q2"]
    period, shown = current_pnc_rows(rows)
    current, _ = pnc_year_to_date(period, shown, rows, [])
    assert current == []


def test_in_the_first_quarter_the_ratio_is_the_quarter_itself():
    rows = [row("IFC", "combined_ratio", "2026-Q1", 91.3)]
    current, _ = pnc_year_to_date("2026-Q1", rows, rows, [])
    assert current[0]["value"] == 91.3
