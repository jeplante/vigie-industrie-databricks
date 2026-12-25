from pathlib import Path

import pytest

from vigie_databricks.finance_extraction import extract_finance_metrics
from vigie_databricks.insurer_contract import load_insurer_contract
from vigie_databricks.value_checks import inconsistent_with_history, load_approved_values, split_suspicious

CONFIG = Path(__file__).resolve().parents[1] / "config"
METRIC = "assets_under_administration"


def row(period, value, metric=METRIC, company="IAG", unit="CAD_BILLION"):
    return dict(observation_id=f"{company}-{period}-{metric}", company_id=company, period_id=period, metric_id=metric,
                value=value, unit=unit)


PUBLISHED = [row("2024-Q4", 259.4), row("2025-Q3", 289.0)]


def test_a_value_far_from_both_references_is_suspicious():
    assert "amount_inconsistent_with_history" in inconsistent_with_history(row("2025-Q4", 3.8), PUBLISHED)
    assert inconsistent_with_history(row("2025-Q4", 341.1), PUBLISHED) is None
    # agreement with one reference is enough
    assert inconsistent_with_history(row("2025-Q4", 3.8), [row("2024-Q4", 259.4), row("2025-Q3", 4.0)]) is None
    assert inconsistent_with_history(row("2025-Q4", 3.8), []) is None


def test_a_ratio_is_suspicious_beyond_25_points():
    history = [row("2024-Q4", 139.0, "licat_ratio", unit="PERCENT"), row("2025-Q3", 138.0, "licat_ratio", unit="PERCENT")]
    assert "ratio_inconsistent" in inconsistent_with_history(row("2025-Q4", 13.9, "licat_ratio", unit="PERCENT"), history)
    assert inconsistent_with_history(row("2025-Q4", 118.0, "licat_ratio", unit="PERCENT"), history) is None


def test_a_large_real_loss_is_not_blocked_as_a_scale_error():
    history = [row("2024-Q4", 0.5, "net_income"), row("2025-Q3", 0.6, "net_income")]
    assert inconsistent_with_history(row("2025-Q4", -0.4, "net_income"), history) is None


def test_only_the_suspicious_value_is_withheld():
    good = row("2025-Q4", 0.25, "net_income")
    kept, blocked = split_suspicious([row("2025-Q4", 3.8), good], PUBLISHED, {})
    assert kept == [good]
    assert [item["observation_id"] for item in blocked] == [f"IAG-2025-Q4-{METRIC}"]
    assert "259.4" in blocked[0]["reason"] and "289.0" in blocked[0]["reason"]


def test_an_approval_releases_that_exact_value_only():
    approved = {f"IAG-2025-Q4-{METRIC}": 3.8}
    assert split_suspicious([row("2025-Q4", 3.8)], PUBLISHED, approved)[1] == []
    assert len(split_suspicious([row("2025-Q4", 3.9)], PUBLISHED, approved)[1]) == 1


def test_the_approval_file_is_validated(tmp_path):
    assert load_approved_values(CONFIG) == {}
    entry = "approved_values:\n  - observation_id: IAG-2025-Q4-net_income\n    value: 0.5\n    approved_on: 2026-12-25\n"
    (tmp_path / "finance_approved_values.yaml").write_text(entry + "    reason: confirmed in the report\n")
    assert load_approved_values(tmp_path) == {"IAG-2025-Q4-net_income": 0.5}
    (tmp_path / "finance_approved_values.yaml").write_text(entry)
    with pytest.raises(ValueError, match="reason"):
        load_approved_values(tmp_path)


def test_footnote_references_before_a_table_amount_are_not_the_amount():
    text = ("Book value per common share7 $79.24 $79.22 $73.44 Assets under management and assets under administration "
            "(in billions)3,8 $341.1 $288.8 $261.3")
    values = {m.metric_id: m.value for m in extract_finance_metrics("IAG", text, load_insurer_contract(CONFIG), reporting_period="2025-Q4")}
    assert values[METRIC] == pytest.approx(341.1)
