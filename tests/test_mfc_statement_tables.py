"""Manulife states its results rounded in prose and exactly in tables; Q4 AUMA only appears in the next Q1 report."""
from pathlib import Path

import pytest

from tests.test_finance_history import candidate, document
from vigie_databricks.finance_extraction import extract_finance_metrics, extract_prior_quarter_metrics
from vigie_databricks.finance_history import VALIDATED_STATUS, validate_historical_candidate
from vigie_databricks.insurer_contract import load_insurer_contract

CONTRACT = load_insurer_contract(Path(__file__).resolve().parents[1] / "config")
PROSE = (
    "• Net income attributed to shareholders of $1.1 billion in 1Q26, compared with $0.5 billion in 1Q25 "
    "• Core earnings of $1.8 billion, up 8% on a constant exchange rate basis from 1Q25. "
)
RESULTS = (
    "Results at a Glance ($ millions, unless otherwise stated) Quarterly Results 1Q26 1Q25 Change "
    "Net income attributed to shareholders1 $ 1,147 $ 485 149% Core earnings $ 1,836 $ 1,767 8% EPS ($) $ 0.65 $ 0.25 178% "
)
AUMA_ROW = (
    "($ millions, unless otherwise stated) 1Q26 4Q25 1Q25 Asia APE sales $ 2,176 $ 1,733 $ 1,938 "
    "Total assets under management and administration ($ billions)(3),(4) 1,705.3 1,704.4 1,603.1 "
    "Total invested assets ($ billions)(4) 461.8 459.9 445.7 "
)
AUMA_PROSE = "AUMA as at March 31, 2026 was $1.7 trillion, a decrease of 1% compared with December 31, 2025. "


def values(text, period="2026-Q1"):
    return {row.metric_id: row.value for row in extract_finance_metrics("MFC", text, CONTRACT, reporting_period=period)}


def prior(text, period="2026-Q1", company="MFC"):
    return [(row.metric_id, row.value, row.unit) for row in extract_prior_quarter_metrics(company, text, CONTRACT, period)]


def test_table_amounts_replace_the_rounded_prose():
    found = values(PROSE + RESULTS + AUMA_ROW + AUMA_PROSE)
    assert found["net_income"] == pytest.approx(1.147)
    assert found["core_earnings"] == pytest.approx(1.836)
    assert found["total_client_assets"] == pytest.approx(1.7053)


def test_a_table_amount_that_disagrees_with_the_prose_is_ignored():
    found = values(PROSE + RESULTS.replace("$ 1,147", "$ 2,110").replace("$ 1,836", "$ 7,521"))
    assert found["net_income"] == 1.1
    assert found["core_earnings"] == 1.8


def test_a_segment_row_is_skipped_for_the_consolidated_row():
    segment = "Asia (US$) Net income attributed to shareholders $ 433 $ 435 2% "
    assert values(PROSE + segment + RESULTS)["net_income"] == pytest.approx(1.147)


def test_a_label_split_by_the_pdf_font_is_read():
    assert values(PROSE + RESULTS.replace("attributed", "attrib uted"))["net_income"] == pytest.approx(1.147)


def test_a_table_read_column_by_column_still_gives_the_current_total():
    scrambled = (
        "3Q24 2Q24 3Q23 Total assets under management and administration ($ billions)(3),(4) Total invested assets ($ billions)(4) "
        "Segregated funds net assets ($ billions)(4) 1,872 $ 1,259 $ 990.9 943.9 282.0 270.1 1,551.5 1,481.5 429.2 "
    )
    text = scrambled + "AUMA as at September 30, 2024 was $1.6 trillion, an increase of 10%. "
    assert values(text, "2024-Q3")["total_client_assets"] == pytest.approx(1.5515)
    assert prior(scrambled.replace("3Q24 2Q24 3Q23", "1Q25 4Q24 1Q24"), "2025-Q1") == []


def test_first_quarter_report_gives_the_december_total():
    assert prior(AUMA_ROW) == [("total_client_assets", pytest.approx(1.7044), "CAD_TRILLION")]


def test_december_total_needs_the_expected_column_headers():
    assert prior(AUMA_ROW.replace("1Q26 4Q25 1Q25", "1Q26 1Q25 4Q25")) == []
    assert prior(AUMA_ROW.replace("1Q26 4Q25 1Q25", "2Q26 1Q26 2Q25"), "2026-Q2") == []
    assert prior(AUMA_ROW, company="GWO") == []


def december(**overrides):
    row = {"observation_id": "MFC-2025-Q4-total_client_assets", "period_id": "2025-Q4", "metric_id": "total_client_assets",
           "value": 1.7044, "unit": "CAD_TRILLION",
           "context": "Total assets under management and administration ($ billions)(3),(4) 1,705.3 1,704.4"}
    return candidate(**{**row, **overrides})


def test_validation_accepts_the_december_total_from_the_next_first_quarter_report_only():
    def check(row, period):
        return validate_historical_candidate(row, document(reporting_period=period), CONTRACT)

    assert check(december(), "2026-Q1") == (VALIDATED_STATUS, None)
    assert check(december(), "2026-Q2")[1] == "source_reporting_period_mismatch"
    assert check(december(), "2025-Q1")[1] == "source_reporting_period_mismatch"
    assert check(december(period_id="2025-Q3"), "2026-Q1")[1] == "source_reporting_period_mismatch"
    earnings = december(metric_id="core_earnings", unit="CAD_BILLION", context="core earnings $ 1,993")
    assert check(earnings, "2026-Q1")[1] == "source_reporting_period_mismatch"
