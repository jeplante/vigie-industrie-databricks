from datetime import UTC, datetime
import json

from vigie_databricks.movement_alerts import alert_rows, blocked_alerts, movement_alerts


def series(company, metric, values, start=2023):
    return [dict(company_id=company, metric_id=metric, period_id=f"{start + i // 4}-Q{i % 4 + 1}", value=v)
            for i, v in enumerate(values)]


STEADY = [100, 100, 100, 100, 104, 106, 105, 107, 110, 112, 111, 113]  # about +5 % a year


def test_a_movement_within_the_issuers_habit_is_silent():
    assert movement_alerts(series("SLF", "assets_under_management", STEADY), "vie") == []


def test_an_unusual_movement_gives_two_sentences_against_the_same_quarter_last_year():
    [alert] = movement_alerts(series("SLF", "assets_under_management", STEADY[:-1] + [150]), "vie")
    assert (alert.company_id, alert.period_id, alert.kind) == ("SLF", "2025-Q4", "ecart")
    assert alert.message.startswith("Sun Life, T4 2025 : actifs sous gestion à 150 G$, +40,2 % sur un an.")
    assert "médiane" in alert.message and alert.message.count(". ") == 1
    assert json.loads(alert.details_json)[0]["previous_period_id"] == "2024-Q4"


def test_a_small_movement_never_alerts_even_for_a_very_stable_series():
    flat = [100] * 11 + [115]
    assert movement_alerts(series("SLF", "assets_under_management", flat), "vie") == []
    assert movement_alerts(series("SLF", "licat_ratio", [150] * 11 + [146]), "vie") == []
    assert len(movement_alerts(series("SLF", "licat_ratio", [150] * 11 + [144]), "vie")) == 1


def test_a_profit_turning_into_a_loss_always_alerts():
    volatile = [0.1, 0.9, 0.2, 0.8, 0.9, 0.1, 0.8, 0.2, 0.1, 0.9, 0.2, -0.01]
    [alert] = movement_alerts(series("DFY", "net_income", volatile), "dommages")
    assert "d’un profit de 0,200 G$ à une perte de 0,010 G$" in alert.message
    assert len(movement_alerts(series("DFY", "net_income", [0.2, 0.2, 0.2, 0.2, -0.1]), "dommages")) == 1  # short history


def test_only_each_issuers_latest_quarter_alerts_and_metrics_are_grouped():
    rows = series("DFY", "net_income", [0.2] * 11 + [-0.03]) + series("DFY", "combined_ratio", [90] * 11 + [101])
    [alert] = movement_alerts(rows, "dommages")
    assert "ratio combiné" in alert.message and alert.message.count(". ") == 1
    assert movement_alerts(series("DFY", "net_income", [0.2] * 10 + [-0.03, 0.2]), "dommages") == []


def test_blocked_value_message_and_table_rows_keep_the_first_date():
    blocked = [dict(company_id="IAG", metric_id="assets_under_administration", period_id="2025-Q4", value=3.8, reason="r",
                    source_url="u")]
    [alert] = blocked_alerts(blocked)
    assert alert.kind == "valeur_bloquee" and "3,8" in alert.message and alert.message.count(". ") == 1
    first, later = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    rows = alert_rows([alert], [], first)
    assert rows[0]["active"] and rows[0]["first_seen_at"] == first
    again = alert_rows([alert], rows, later)
    assert again[0]["first_seen_at"] == first and again[0]["last_seen_at"] == later
    gone = alert_rows([], again, later)
    assert gone[0]["active"] is False and gone[0]["last_seen_at"] == later


def test_a_long_list_names_two_other_metrics_and_counts_the_rest():
    rows = []
    for metric in ("net_income", "operating_income", "insurance_revenue", "core_earnings"):
        rows += series("DFY", metric, [0.2] * 11 + [0.5])
    [alert] = movement_alerts(rows, "dommages")
    assert alert.message.endswith("; et 1 autre indicateur.") and len(json.loads(alert.details_json)) == 4
