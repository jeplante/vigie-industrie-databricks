from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Sequence

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
COMPARISON_COLUMNS = (
    "company_id",
    "metric_id",
    "current_period_id",
    "current_value",
    "previous_period_id",
    "previous_value",
    "change_value",
    "change_pct",
    "direction",
)


@dataclass(frozen=True)
class GoldConfig:
    catalog: str
    schema: str
    gold_table: str
    silver_table: str = "silver_observations"
    news_table: str = "gold_news"
    news_ai_audit_table: str = "news_ai_run_audit"
    finance_documents_table: str = "financial_documents"
    finance_audit_table: str = "finance_run_audit"
    editorial_news_table: str = "editorial_news"
    operations_audit_table: str = "operations_monitor_audit"
    vigie_alerts_table: str = "vigie_alerts"

    @classmethod
    def from_environment(cls) -> "GoldConfig":
        values = {
            "catalog": os.environ.get("GOLD_CATALOG", ""),
            "schema": os.environ.get("GOLD_SCHEMA", ""),
            "gold_table": os.environ.get("GOLD_TABLE", ""),
            "silver_table": os.environ.get("SILVER_TABLE", "silver_observations"),
            "news_table": os.environ.get("GOLD_NEWS_TABLE", "gold_news"),
            "news_ai_audit_table": os.environ.get("NEWS_AI_AUDIT_TABLE", "news_ai_run_audit"),
            "finance_documents_table": os.environ.get("FINANCE_DOCUMENTS_TABLE", "financial_documents"),
            "finance_audit_table": os.environ.get("FINANCE_AUDIT_TABLE", "finance_run_audit"),
            "editorial_news_table": os.environ.get("EDITORIAL_NEWS_TABLE", "editorial_news"),
            "operations_audit_table": os.environ.get("OPERATIONS_AUDIT_TABLE", "operations_monitor_audit"),
            "vigie_alerts_table": os.environ.get("VIGIE_ALERTS_TABLE", "vigie_alerts"),
        }
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise ValueError(f"Missing Gold configuration: {', '.join(sorted(missing))}")
        for name, value in values.items():
            if not IDENTIFIER_PATTERN.fullmatch(value):
                raise ValueError(f"Invalid trusted Gold identifier for {name}")
        return cls(**values)

    @property
    def qualified_table(self) -> str:
        return ".".join(f"`{part}`" for part in (self.catalog, self.schema, self.gold_table))


def connect_to_warehouse() -> Any:
    from databricks import sql
    from databricks.sdk.core import Config

    warehouse_id = os.environ.get("DATABRICKS_WAREHOUSE_ID")
    if not warehouse_id:
        raise RuntimeError("The App SQL Warehouse resource did not provide DATABRICKS_WAREHOUSE_ID")

    config = Config()
    return sql.connect(
        server_hostname=config.host.replace("https://", ""),
        http_path=f"/sql/1.0/warehouses/{warehouse_id}",
        credentials_provider=lambda: config.authenticate,
    )


def _query(connection: Any, statement: str, parameters: Sequence[Any] = ()) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(statement, parameters)
        columns = [column[0] for column in cursor.description or ()]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def fetch_companies(connection: Any, config: GoldConfig) -> list[str]:
    rows = _query(
        connection,
        f"""
        SELECT DISTINCT company_id
        FROM {config.qualified_table}
        WHERE company_id IN ('MFC', 'SLF', 'GWO', 'IAG')
        ORDER BY company_id
        """,
    )
    return [row["company_id"] for row in rows]


def fetch_company_metrics(connection: Any, config: GoldConfig, company_id: str) -> list[str]:
    rows = _query(
        connection,
        f"""
        SELECT DISTINCT metric_id
        FROM {config.qualified_table}
        WHERE company_id = ?
          AND metric_id IS NOT NULL
        ORDER BY metric_id
        """,
        (company_id,),
    )
    return [row["metric_id"] for row in rows]


def fetch_comparison(
    connection: Any,
    config: GoldConfig,
    company_id: str,
    metric_id: str | None = None,
) -> list[dict[str, Any]]:
    filters = ["company_id = ?"]
    parameters: list[Any] = [company_id]
    if metric_id is not None:
        filters.append("metric_id = ?")
        parameters.append(metric_id)
    columns = ", ".join(COMPARISON_COLUMNS)
    return _query(
        connection,
        f"""
        SELECT {columns}
        FROM {config.qualified_table}
        WHERE {' AND '.join(filters)}
        ORDER BY metric_id
        """,
        parameters,
    )


def _as_list(value: Any) -> list[Any]:
    """SQL arrays arrive as numpy arrays from the connector, whose truth value is ambiguous."""
    return [] if value is None else list(value)


def fetch_comparison_all(connection: Any, config: GoldConfig, company_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    """Every company's comparison rows in one statement (same rows as fetch_comparison per company)."""
    company_ids = list(company_ids)
    columns = ", ".join(COMPARISON_COLUMNS)
    rows = _query(
        connection,
        f"""
        SELECT {columns}
        FROM {config.qualified_table}
        WHERE company_id IN ({", ".join("?" for _ in company_ids)})
        ORDER BY company_id, metric_id
        """,
        company_ids,
    )
    grouped: dict[str, list[dict[str, Any]]] = {company: [] for company in company_ids}
    for row in rows:
        grouped[row["company_id"]].append(row)
    return grouped


def fetch_latest_finance_provenance_all(connection: Any, config: GoldConfig, company_ids: Sequence[str]) -> dict[str, dict[str, Any] | None]:
    """The latest collected document of every company in one statement (same choice as the per-company read)."""
    company_ids = list(company_ids)
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_documents_table))
    rows = _query(connection, f"""
        SELECT company_id, reporting_period, source_url, content_hash, fetched_at, acquisition_status
        FROM (
            SELECT company_id, reporting_period, source_url, content_hash, fetched_at, acquisition_status,
                   row_number() OVER (PARTITION BY company_id ORDER BY reporting_period DESC, fetched_at DESC, document_id DESC) AS document_rank
            FROM {table}
            WHERE acquisition_status IN ('fetched', 'unchanged') AND company_id IN ({", ".join("?" for _ in company_ids)})
        )
        WHERE document_rank = 1
        """, company_ids)
    latest: dict[str, dict[str, Any] | None] = {company: None for company in company_ids}
    for row in rows:
        latest[row["company_id"]] = row
    return latest


def fetch_news_all(connection: Any, config: GoldConfig, company_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    """The newest 20 official articles of every company in one statement (as fetch_news per company)."""
    company_ids = list(company_ids)
    rows = _query(connection, f"""
        SELECT article_id, source, source_url, title, published_at, summary, categories, relevant_company_ids, news_company
        FROM (
            SELECT article_id, source, source_url, title, published_at, fetched_at, summary, categories, relevant_company_ids, news_company,
                   row_number() OVER (PARTITION BY news_company ORDER BY published_at DESC NULLS LAST, fetched_at DESC, article_id) AS news_rank
            FROM (
                SELECT article_id, source, source_url, title, published_at, fetched_at, summary, categories, relevant_company_ids,
                       explode(relevant_company_ids) AS news_company
                FROM {_news_table(config)}
                WHERE {' AND '.join(_official_news_filters())}
            )
            WHERE news_company IN ({", ".join("?" for _ in company_ids)})
        )
        WHERE news_rank <= 20
        ORDER BY news_company, news_rank
        """, company_ids)
    grouped: dict[str, list[dict[str, Any]]] = {company: [] for company in company_ids}
    for row in rows:
        company = row.pop("news_company")
        grouped[company].append(row)
    return grouped


def fetch_editorial_news_all(connection: Any, config: GoldConfig, company_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    """Editorial articles per company: only those that name the company (as on the P&C side).

    The trade feeds are mostly U.S. and P&C news; an article naming no insurer is noise, not context.
    """
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.editorial_news_table))
    rows = _query(connection, f"""
        SELECT article_id, source, source_type, source_url, title, summary, published_at, categories, relevant_company_ids
        FROM {table}
        WHERE enrichment_status = 'succeeded' AND published_at >= current_timestamp() - INTERVAL 365 DAYS
          AND size(relevant_company_ids) > 0
        ORDER BY published_at DESC NULLS LAST, article_id
        """)
    tagged = [(row, _as_list(row.get("relevant_company_ids"))) for row in rows]
    return {
        company: [row for row, tags in tagged if company in tags][:20]
        for company in company_ids
    }


def fetch_metric_history(connection: Any, config: GoldConfig, metric_id: str) -> list[dict[str, Any]]:
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.silver_table))
    return _query(
        connection,
        f"""
        SELECT company_id, metric_id, period_id, value
        FROM {table}
        WHERE metric_id = ?
          AND company_id IN ('MFC', 'SLF', 'GWO', 'IAG')
          AND period_id RLIKE '^20[0-9]{{2}}-Q[1-4]$'
        ORDER BY period_id, company_id
        """,
        (metric_id,),
    )



def fetch_recent_history_all(connection: Any, config: GoldConfig, company_ids: Sequence[str], quarters: int = 6) -> list[dict[str, Any]]:
    """Validated quarterly values of every metric for the last ``quarters`` quarters, one statement (chat context)."""
    if not company_ids or not all(re.fullmatch(r"[A-Z]{2,5}", company) for company in company_ids):
        raise ValueError("Invalid company identifiers")
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.silver_table))
    companies = ", ".join(f"'{company}'" for company in company_ids)
    rows = _query(
        connection,
        f"""
        SELECT company_id, metric_id, period_id, value
        FROM {table}
        WHERE company_id IN ({companies})
          AND period_id RLIKE '^20[0-9]{{2}}-Q[1-4]$'
        ORDER BY period_id, company_id, metric_id
        """,
    )
    periods = sorted({row["period_id"] for row in rows})[-quarters:]
    return [row for row in rows if row["period_id"] in periods]

# www.sec.gov carries Sun Life's results since 2026-11 (its own 6-K filings): sunlife.com refuses automated readers.
OFFICIAL_NEWS_HOSTS = "('www.manulife.com', 'www.sunlife.com', 'www.sec.gov', 'www.greatwestlifeco.com', 'ia.ca')"


def _official_news_filters() -> list[str]:
    # Official articles are stored without a parsed publication date, so the window falls back to
    # the collection time; a plain `published_at >= ...` silently dropped every one of them.
    return [
        "enrichment_status = 'succeeded'",
        "COALESCE(published_at, fetched_at) >= current_timestamp() - INTERVAL 365 DAYS",
        f"parse_url(source_url, 'HOST') IN {OFFICIAL_NEWS_HOSTS}",
    ]


def _news_table(config: GoldConfig) -> str:
    return ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.news_table))


def fetch_news(connection: Any, config: GoldConfig, company_id: str | None = None) -> list[dict[str, Any]]:
    filters = _official_news_filters()
    parameters: list[Any] = []
    if company_id:
        filters.append("array_contains(relevant_company_ids, ?)")
        parameters.append(company_id)
    return _query(
        connection,
        f"""
        SELECT article_id, source, source_url, title, published_at,
               summary, categories, relevant_company_ids
        FROM {_news_table(config)}
        WHERE {' AND '.join(filters)}
        ORDER BY published_at DESC NULLS LAST, fetched_at DESC, article_id
        LIMIT 20
        """,
        parameters,
    )


def fetch_official_news_counts(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    """Articles the App can show, per company, with the latest collection time (sidebar status)."""
    return _query(
        connection,
        f"""
        SELECT company_id, count(*) AS n, max(fetched_at) AS last_fetch
        FROM (
            SELECT explode(relevant_company_ids) AS company_id, fetched_at
            FROM {_news_table(config)}
            WHERE {' AND '.join(_official_news_filters())}
        )
        GROUP BY company_id
        """,
    )


def fetch_latest_finance_attempts(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    """Latest acquisition attempt per company, whatever its status, to show which source failed."""
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_documents_table))
    return _query(
        connection,
        f"""
        SELECT company_id, reporting_period, acquisition_status, error_code, fetched_at
        FROM (
            SELECT company_id, reporting_period, acquisition_status, error_code, fetched_at,
                   row_number() OVER (PARTITION BY company_id ORDER BY fetched_at DESC, document_id DESC) AS attempt_rank
            FROM {table}
            WHERE company_id IN ('MFC', 'SLF', 'GWO', 'IAG')
        )
        WHERE attempt_rank = 1
        """,
    )


def fetch_editorial_news(connection: Any, config: GoldConfig, company_id: str | None = None) -> list[dict[str, Any]]:
    filters = ["enrichment_status = 'succeeded'", "published_at >= current_timestamp() - INTERVAL 365 DAYS"]
    parameters: list[Any] = []
    if company_id:
        filters.append("array_contains(relevant_company_ids, ?)")
        parameters.append(company_id)
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.editorial_news_table))
    return _query(connection, f"""
        SELECT article_id, source, source_type, source_url, title, summary, published_at, categories, relevant_company_ids
        FROM {table}
        WHERE {' AND '.join(filters)}
        ORDER BY published_at DESC NULLS LAST, article_id
        LIMIT 20
        """, parameters)


def fetch_latest_news_ai_audit(connection: Any, config: GoldConfig) -> dict[str, Any] | None:
    table = ".".join(
        f"`{part}`" for part in (config.catalog, config.schema, config.news_ai_audit_table)
    )
    rows = _query(
        connection,
        f"""
        SELECT run_id, observed_at, input_rows, model_calls, max_model_calls,
               succeeded_rows, failed_rows, invalid_output_rows, deferred_rows,
               model_name, prompt_version
        FROM {table}
        ORDER BY observed_at DESC, run_id DESC
        LIMIT 1
        """,
    )
    return rows[0] if rows else None


def fetch_official_news_audit(connection: Any, config: GoldConfig) -> dict[str, Any] | None:
    table = f'`{config.catalog}`.`{config.schema}`.`official_news_audit`'
    base = 'run_id, observed_at, sources_succeeded, articles, inserted_rows, updated_rows, model_calls'
    try:
        rows = _query(connection, f'SELECT {base}, per_source_json FROM {table} ORDER BY observed_at DESC LIMIT 1')
    except Exception:  # the per-source column only exists once a run has recorded it
        rows = _query(connection, f'SELECT {base} FROM {table} ORDER BY observed_at DESC LIMIT 1')
    return rows[0] if rows else None


def fetch_latest_operations_alerts(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.operations_audit_table))
    return _query(connection, f"""
        WITH latest AS (SELECT run_id FROM {table} ORDER BY observed_at DESC, run_id DESC LIMIT 1)
        SELECT status, alert_type, severity, entity, message, observed_at
        FROM {table}
        WHERE run_id = (SELECT run_id FROM latest)
        ORDER BY severity DESC, alert_type, entity
    """)


def fetch_vigie_alerts(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    """Active unusual movements and withheld values written by the operations monitor."""
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.vigie_alerts_table))
    return _query(connection, f"""
        SELECT kind, universe, company_id, period_id, message, details_json
        FROM {table}
        WHERE active
        ORDER BY first_seen_at DESC, alert_id
    """)


def fetch_vigie_highlights(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    """The quarter's explanations with their quotes, one row per insurer and quarter, life and P&C."""
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, "vigie_highlights"))
    return _query(connection, f"""
        SELECT universe, company_id, period_id, status, sentences_json, origin
        FROM {table}
    """)


def fetch_finance_provenance(
    connection: Any, config: GoldConfig, company_id: str, reporting_period: str
) -> dict[str, Any] | None:
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_documents_table))
    rows = _query(connection, f"""
        SELECT company_id, reporting_period, source_url, content_hash, fetched_at,
               acquisition_status
        FROM {table}
        WHERE company_id = ? AND reporting_period = ?
          AND acquisition_status IN ('fetched', 'unchanged')
        ORDER BY fetched_at DESC, document_id DESC
        LIMIT 1
        """, (company_id, reporting_period))
    return rows[0] if rows else None


def fetch_latest_finance_provenance(
    connection: Any, config: GoldConfig, company_id: str
) -> dict[str, Any] | None:
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_documents_table))
    rows = _query(connection, f"""
        SELECT company_id, reporting_period, source_url, content_hash, fetched_at, acquisition_status
        FROM {table}
        WHERE company_id = ? AND acquisition_status IN ('fetched', 'unchanged')
        ORDER BY reporting_period DESC, fetched_at DESC, document_id DESC
        LIMIT 1
        """, (company_id,))
    return rows[0] if rows else None


def fetch_finance_document_periods(connection: Any, config: GoldConfig) -> list[dict[str, Any]]:
    """Return traceable quarterly documents for chart completeness indicators."""
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_documents_table))
    return _query(connection, f"""
        SELECT company_id, reporting_period, source_url
        FROM {table}
        WHERE company_id IN ('MFC', 'SLF', 'GWO', 'IAG')
          AND acquisition_status IN ('fetched', 'unchanged')
          AND reporting_period RLIKE '^20[0-9]{{2}}-Q[1-4]$'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY company_id, reporting_period ORDER BY fetched_at DESC, document_id DESC) = 1
        """)


def fetch_latest_finance_audit(connection: Any, config: GoldConfig) -> dict[str, Any] | None:
    table = ".".join(f"`{part}`" for part in (config.catalog, config.schema, config.finance_audit_table))
    rows = _query(connection, f"""
        SELECT run_id, observed_at, sources_succeeded, sources_failed,
               documents_fetched, documents_unchanged, candidate_observations,
               ai_model_calls, retention_deleted_files, quality_status
        FROM {table}
        ORDER BY observed_at DESC, run_id DESC
        LIMIT 1
        """)
    return rows[0] if rows else None
