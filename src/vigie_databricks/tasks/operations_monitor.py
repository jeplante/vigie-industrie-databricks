"""Databricks task that turns quality failures into Job notifications."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json

from databricks.sdk import WorkspaceClient
from pyspark.sql import SparkSession

from vigie_databricks.highlight_storage import update_highlights
from vigie_databricks.movement_alerts import ALERTS_SCHEMA, alert_rows, blocked_alerts, movement_alerts
from vigie_databricks.operations_monitor import (MAX_DAILY_DBUS, OperationsAlert, evaluate_news_freshness, evaluate_operations, evaluate_pnc,
                                                evaluate_usage, latest_completed_quarter)


AUDIT_SCHEMA = "run_id string,observed_at timestamp,status string,alert_type string,severity string,entity string,message string"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold-object", default="workspace.vigie.gold_observations")
    parser.add_argument("--finance-audit-object", default="workspace.vigie.finance_run_audit")
    parser.add_argument("--validated-object", default="workspace.vigie.finance_history_validated")
    parser.add_argument("--audit-object", default="workspace.vigie.operations_monitor_audit")
    parser.add_argument("--pnc-gold-object", default="workspace.vigie.pnc_gold_observations")
    parser.add_argument("--pnc-news-object", default="workspace.vigie.pnc_official_news")
    parser.add_argument("--news-audit-object", default="workspace.vigie.official_news_audit")
    parser.add_argument("--pnc-news-audit-object", default="workspace.vigie.pnc_news_audit")
    parser.add_argument("--silver-object", default="workspace.vigie.silver_observations")
    parser.add_argument("--blocked-object", default="workspace.vigie.finance_blocked_observations")
    parser.add_argument("--alerts-object", default="workspace.vigie.vigie_alerts")
    parser.add_argument("--highlights-object", default="workspace.vigie.vigie_highlights")
    parser.add_argument("--app-name", default="vigie-gold-viewer")
    parser.add_argument("--max-daily-dbus", type=float, default=MAX_DAILY_DBUS)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--dry-run", choices=("true", "false"), default="true")
    return parser.parse_args()


def _rows(spark: SparkSession, statement: str) -> list[dict]:
    return [row.asDict(recursive=True) for row in spark.sql(statement).collect()]


def publish_vigie_alerts(spark: SparkSession, target: str, alerts: list, now: datetime) -> list[dict]:
    """Merge the current alerts into the table read by the App; ended ones stay, marked inactive."""
    exists = spark.catalog.tableExists(target)
    rows = alert_rows(alerts, _rows(spark, f"SELECT * FROM {target}") if exists else [], now)
    fields = [field.split(" ")[0] for field in ALERTS_SCHEMA.split(",")]
    batch = spark.createDataFrame([tuple(row[field] for field in fields) for row in rows], ALERTS_SCHEMA)
    if not exists:
        batch.write.format("delta").saveAsTable(target)
        return rows
    batch.createOrReplaceTempView("vigie_alerts_batch")
    try:
        spark.sql(f"MERGE INTO {target} t USING vigie_alerts_batch s ON t.alert_id = s.alert_id "
                  "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
    finally:
        spark.catalog.dropTempView("vigie_alerts_batch")
    return rows


def main() -> None:
    args = _arguments()
    spark = SparkSession.builder.getOrCreate()
    observed_at = datetime.now(UTC)
    expected_period = latest_completed_quarter(observed_at)
    gold_rows = [row.asDict(recursive=True) for row in spark.table(args.gold_object).collect()]
    audit_rows = spark.sql(
        f"SELECT * FROM {args.finance_audit_object} ORDER BY observed_at DESC, run_id DESC LIMIT 1"
    ).collect()
    finance_audit = audit_rows[0].asDict(recursive=True) if audit_rows else None
    rejected_current = [row.asDict(recursive=True) for row in spark.sql(
        f"SELECT company_id,period_id,metric_id,validation_reason FROM {args.validated_object} "
        f"WHERE period_id>='{expected_period}' AND validation_status='rejected'"
    ).collect()]
    app = WorkspaceClient().apps.get(args.app_name)
    app_state = str(getattr(getattr(app, "app_status", None), "state", "") or "").split(".")[-1]
    compute_state = str(getattr(getattr(app, "compute_status", None), "state", "") or "").split(".")[-1]
    alerts = evaluate_operations(
        gold_rows, finance_audit, rejected_current, expected_period=expected_period,
        app_state=app_state, compute_state=compute_state,
    )
    pnc_rows = None
    try:
        blocked = _rows(spark, f"SELECT * FROM {args.blocked_object}") if spark.catalog.tableExists(args.blocked_object) else []
    except Exception as error:
        blocked = None
        alerts.append(OperationsAlert("blocked_values_unreadable", "warning", "finance", f"Valeurs bloquées illisibles: {str(error)[:160]}"))
    # A withheld value needs a person: confirm it in config/finance_approved_values.yaml or fix the extraction.
    alerts += [OperationsAlert("value_blocked", "critical", alert.company_id, alert.message) for alert in blocked_alerts(blocked or [])]
    try:
        pnc_rows = [row.asDict(recursive=True) for row in spark.sql(
            f"SELECT company_id, metric_id, period_id, value, validation_status FROM {args.pnc_gold_object}"
        ).collect()]
        pnc_news = [row.asDict(recursive=True) for row in spark.sql(
            f"SELECT company_id, title, published_at FROM {args.pnc_news_object} "
            "WHERE COALESCE(published_at, fetched_at) >= current_timestamp() - INTERVAL 120 DAYS"
        ).collect()]
        alerts += evaluate_pnc(pnc_rows, pnc_news, now=observed_at)
    except Exception as error:  # an unreadable P&C table is itself worth an alert, never a monitor crash
        alerts.append(OperationsAlert("pnc_unreadable", "warning", "pnc", f"Tables P&C illisibles: {str(error)[:160]}"))
    try:  # a partial read must not mark live alerts as ended, so the table is written only when every source was read
        if blocked is None or pnc_rows is None:
            raise RuntimeError("sources incomplètes")
        life_rows = _rows(spark, f"SELECT company_id, metric_id, period_id, value FROM {args.silver_object}")
        vigie_alerts = movement_alerts(life_rows, "vie") + movement_alerts(
            [row for row in pnc_rows if row.get("validation_status") == "validated_quarterly"], "dommages") + blocked_alerts(blocked)
        if args.dry_run == "false":
            publish_vigie_alerts(spark, args.alerts_object, vigie_alerts, observed_at)
        print(json.dumps({"vigie_alerts": [alert.message for alert in vigie_alerts]}, ensure_ascii=False))
    except Exception as error:
        alerts.append(OperationsAlert("vigie_alerts_failed", "warning", "vigie", f"Alertes d'écart non mises à jour: {str(error)[:160]}"))
    try:  # the quarter's explanations: written once per report, so most days nothing is generated
        if pnc_rows is None:
            raise RuntimeError("sources incomplètes")
        written, failures = update_highlights(
            spark, args.highlights_object.rsplit(".", 1)[0], args.highlights_object,
            _rows(spark, f"SELECT company_id, metric_id, period_id, value FROM {args.silver_object}"),
            [row for row in pnc_rows if row.get("validation_status") == "validated_quarterly"], observed_at, write=args.dry_run == "false")
        print(json.dumps({"highlights_written": written, "highlight_failures": failures}, ensure_ascii=False))
        if failures:
            raise RuntimeError("; ".join(f"{company}: {reason}" for company, reason in sorted(failures.items())))
    except Exception as error:
        alerts.append(OperationsAlert("highlights_failed", "warning", "vigie", f"Faits saillants non mis à jour: {str(error)[:160]}"))
    latest_runs = {}
    for feed, table in (("official_news", args.news_audit_object), ("pnc_news", args.pnc_news_audit_object)):
        try:
            latest_runs[feed] = spark.sql(f"SELECT max(observed_at) AS latest FROM {table}").collect()[0]["latest"]
        except Exception:  # an unreadable audit is reported as "no run recorded"
            latest_runs[feed] = None
    alerts += evaluate_news_freshness(latest_runs, observed_at)
    try:
        usage = [(row["usage_date"], row["dbus"]) for row in spark.sql(
            "SELECT usage_date, sum(usage_quantity) AS dbus FROM system.billing.usage "
            "WHERE usage_unit = 'DBU' AND usage_date >= date_sub(current_date(), 3) GROUP BY usage_date"
        ).collect()]
        alerts += evaluate_usage(usage, observed_at.date(), args.max_daily_dbus)
    except Exception as error:  # billing tables may be unreadable; never fail the monitor for that
        print(json.dumps({"usage_check": "unavailable", "reason": str(error)[:200]}))
    rows = [
        {
            "run_id": args.run_id, "observed_at": observed_at, "status": "alert",
            "alert_type": alert.alert_type, "severity": alert.severity,
            "entity": alert.entity, "message": alert.message,
        }
        for alert in alerts
    ] or [{
        "run_id": args.run_id, "observed_at": observed_at, "status": "healthy",
        "alert_type": "none", "severity": "info", "entity": "vigie",
        "message": f"Finance, {expected_period}, P&C, actualités et App validés.",
    }]
    if args.dry_run == "false":
        spark.createDataFrame(rows, AUDIT_SCHEMA).write.format("delta").mode("append").saveAsTable(args.audit_object)
    print(json.dumps({"expected_period": expected_period, "alerts": rows, "dry_run": args.dry_run == "true"}, default=str, sort_keys=True))
    if alerts:
        raise RuntimeError(f"{len(alerts)} operational alert(s) detected")


if __name__ == "__main__":
    main()
