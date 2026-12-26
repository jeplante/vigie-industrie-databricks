"""Reads the published results and their stored reports, and writes ``workspace.vigie.vigie_highlights``."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable, Iterable, Mapping

from vigie_databricks.finance_extraction import extract_document_text
from vigie_databricks.highlights import MODEL, NO_CAUSE, PUBLISHED, SCHEMA, Document, aviva_subject, is_current, load_reviewed, reviewed_sentences, subjects, write_highlight

DOCUMENT_TABLES = {"vie": "financial_documents", "dommages": "pnc_financial_documents"}


def read_document(row: Mapping[str, Any]) -> Document:
    content = Path(row["raw_content_path"]).read_bytes()
    if hashlib.sha256(content).hexdigest() != row["content_hash"]:
        raise ValueError("document_hash_mismatch")
    text = extract_document_text(content, row.get("content_type") or "application/pdf",
                                 pdf_extraction_mode="layout" if row["company_id"] == "TD" else "plain")
    return Document(text, row["source_url"], row["content_hash"])


def read_statement(row: Mapping[str, Any]) -> Document:
    """Aviva Canada's media statement: its page is read again, only when a text has to be written."""
    from vigie_databricks.pnc_aviva import HOSTS, statement_text
    from vigie_databricks.pnc_news import http_get

    return Document(statement_text(http_get(row["source_url"], HOSTS)), row["source_url"], row["content_hash"])


def call_model(payload: dict[str, Any]) -> Mapping[str, Any]:
    """The endpoint is rate-limited: wait and retry before giving up until the next daily run."""
    import requests
    from vigie_databricks.finance_ai import call_finance_model

    for attempt in range(5):
        try:
            return call_finance_model(payload, MODEL)
        except requests.HTTPError as error:
            if attempt == 4 or error.response is None or error.response.status_code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


def highlight_rows(universe: str, observations: Iterable[Mapping[str, Any]], documents: Iterable[Mapping[str, Any]],
                   stored: Mapping[str, Mapping[str, Any]], now: datetime, *, read: Callable[[Mapping[str, Any]], Document] = read_document,
                   call: Callable[[dict[str, Any]], Mapping[str, Any]] = call_model,
                   reviewed: Mapping[tuple[str, str], list[dict[str, str]]] | None = None,
                   targets: Mapping[str, tuple] | None = None) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """(rows to write, error per insurer). An insurer in error keeps its previous row and is tried again the next day."""
    reviewed = load_reviewed() if reviewed is None else reviewed
    documents, rows, errors = list(documents), [], {}
    for company, (period, current, previous) in sorted((subjects(universe, observations) if targets is None else targets).items()):
        own = {row["content_hash"]: row for row in documents if row["company_id"] == company and row["reporting_period"] == period
               and row.get("raw_content_path") and row.get("content_hash")}
        key, hashes, person = f"{company}-{period}", ",".join(sorted(own)), reviewed.get((company, period))
        if not own or is_current(stored.get(key), hashes, person):
            continue
        try:
            texts = [read(own[content_hash]) for content_hash in sorted(own)]
            if person is not None:
                sentences, origin = reviewed_sentences(person, texts), "reviewed"
            else:
                sentences, refusals = write_highlight(universe, company, period, current, previous, texts, call)
                origin = MODEL
                print(json.dumps({"highlight": key, "sentences": sentences, "refusals": refusals}, ensure_ascii=False))
        except Exception as error:  # one report or call that fails must not hide the other insurers
            errors[company] = f"{type(error).__name__}: {str(error)[:120]}"
            continue
        rows.append({"highlight_id": key, "universe": universe, "company_id": company, "period_id": period,
                     "status": PUBLISHED if sentences else NO_CAUSE, "sentences_json": json.dumps(sentences, ensure_ascii=False),
                     "document_hashes": hashes, "origin": origin, "generated_at": now})
    return rows, errors


def update_highlights(spark, namespace: str, table: str, life_rows, pnc_rows, now: datetime, *, write: bool) -> tuple[int, dict[str, str]]:
    from vigie_databricks.finance_storage import _upsert_rows

    stored = {row["highlight_id"]: row.asDict() for row in spark.table(table).collect()} if spark.catalog.tableExists(table) else {}
    rows, errors = [], {}
    for universe, observations in (("vie", life_rows), ("dommages", pnc_rows)):
        documents = [row.asDict() for row in spark.sql(
            f"SELECT company_id, reporting_period, content_type, raw_content_path, content_hash, source_url FROM {namespace}.{DOCUMENT_TABLES[universe]} "
            "WHERE acquisition_status IN ('fetched', 'unchanged')").collect()]
        new, failed = highlight_rows(universe, observations, documents, stored, now)
        rows, errors = rows + new, errors | failed
    statements = [row.asDict() for row in spark.sql(
        f"SELECT company_id, period_id, value, source_url, source_document_hash FROM {namespace}.pnc_gold_observations "
        "WHERE company_id = 'AV' AND metric_id = 'combined_ratio' AND validation_status IN ('validated_semiannual', 'validated_annual')").collect()]
    pages = [{"company_id": "AV", "reporting_period": row["period_id"], "raw_content_path": row["source_url"],
              "content_hash": row["source_document_hash"], "source_url": row["source_url"]} for row in statements]
    new, failed = highlight_rows("dommages", (), pages, stored, now, read=read_statement, targets=aviva_subject(statements))
    rows, errors = rows + new, errors | failed
    if write:  # also creates the empty table, so that the App's grant can be given
        _upsert_rows(spark, table, rows, SCHEMA, "highlight_id")
    return len(rows), errors
