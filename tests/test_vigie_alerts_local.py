"""Delta writes of the alert table and of the withheld values, on local Spark."""
from datetime import UTC, datetime
import os
import shutil
from uuid import uuid4

import pytest

from vigie_databricks.movement_alerts import blocked_alerts
from vigie_databricks.tasks.finance_live import _replace_blocked
from vigie_databricks.tasks.operations_monitor import publish_vigie_alerts

pytestmark = pytest.mark.local_spark
BLOCKED = dict(observation_id="IAG-2025-Q4-assets_under_administration", company_id="IAG", metric_id="assets_under_administration",
               period_id="2025-Q4", value=3.8, unit="CAD_BILLION", reason="r", run_id="1", observed_at=datetime(2026, 1, 1, tzinfo=UTC))


@pytest.fixture(scope="module")
def spark(tmp_path_factory):
    if shutil.which("java") is None and not os.environ.get("JAVA_HOME"):
        pytest.skip("Spark local tests require Java (JAVA_HOME or java on PATH).")
    delta = pytest.importorskip("delta")
    from pyspark.sql import SparkSession

    session = delta.configure_spark_with_delta_pip(
        SparkSession.builder.master("local[2]").appName("vigie-alerts-tests")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")).getOrCreate()
    yield session


def test_alerts_are_created_updated_and_ended_without_duplicates(spark):
    table = f"alerts_{uuid4().hex}"
    first, second, third = (datetime(2026, 1, day, tzinfo=UTC) for day in (1, 2, 3))
    try:
        publish_vigie_alerts(spark, table, blocked_alerts([BLOCKED]), first)
        publish_vigie_alerts(spark, table, blocked_alerts([BLOCKED]), second)
        [row] = spark.table(table).collect()
        assert row["active"] and row["first_seen_at"] < row["last_seen_at"]
        publish_vigie_alerts(spark, table, [], third)
        [row] = spark.table(table).collect()
        assert row["active"] is False
        publish_vigie_alerts(spark, table, [], third)  # nothing to write: an empty batch must not fail
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {table}")


def test_withheld_values_are_replaced_at_each_run(spark):
    table = f"blocked_{uuid4().hex}"
    try:
        _replace_blocked(spark, table, [BLOCKED])
        assert [row["value"] for row in spark.table(table).collect()] == [3.8]
        _replace_blocked(spark, table, [])
        assert spark.table(table).count() == 0
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {table}")
