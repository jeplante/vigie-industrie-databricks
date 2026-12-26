"""Year-to-date ratios published by Intact and Definity, read from the table of the quarter's own report.

Amounts are summed from the published quarters; a ratio cannot be, so the issuer's own cumulative figure is read,
for this year and last year (both are columns of the same table). Rows go to ``pnc_gold_observations`` with their
own status and period label (``2026-Q3-YTD``): everything that reads quarters ignores them.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable

from vigie_databricks.pnc_auto_review import CALENDAR_BASIS, DISCLOSURE_SCOPE, period_end
from vigie_databricks.pnc_extraction import _ReportText

STATUS = "validated_year_to_date"
RATIOS = {"IFC": ("combined_ratio",), "DFY": ("combined_ratio", "claims_ratio", "expense_ratio")}
LABELS = {"combined_ratio": "Combined ratio", "claims_ratio": "Claims ratio", "expense_ratio": "Expense ratio"}
_GAP = r"[\s.]*"
_RESTATED = r"(?:\s*\.?\s*\(?Restated\)?(?:[.\s]+\d+)?)?"
_CELL = r"(\d{2,3}\.\d)\s*%"
_CHANGE = r"(?:\(?\d+(?:\.\d+)?\)?|-+)\s*pts"
_HEADER = re.compile(
    r"Consolidated (?:Highlights|Results)" + _GAP + r"\(in millions[^)]*\)" + _GAP
    + r"Q(?P<quarter>[1-4])[- ](?P<year>20\d\d)" + _RESTATED + _GAP + r"Q(?P=quarter)[- ](?P<prior>20\d\d)" + _RESTATED + _GAP + "Change" + _GAP
    + r"(?:(?:YTD|H1|FY)[- ])?(?P<year_total>20\d\d)(?: YTD)?" + _RESTATED + _GAP
    + r"(?:(?:YTD|H1|FY)[- ])?(?P<prior_total>20\d\d)(?: YTD)?" + _RESTATED + _GAP + "Change(?P<body>.{0,6000})",
    re.IGNORECASE | re.DOTALL)


def visible_text(content: str) -> str:
    parser = _ReportText()
    parser.feed(content)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def extract_year_to_date(company_id: str, content: str, period_id: str) -> dict[str, tuple[float, float, float, float, str]]:
    """metric -> (quarter, prior-year quarter, year to date, prior year to date, excerpt) for ``period_id``."""
    header = _HEADER.search(visible_text(content))
    if not header:
        return {}
    year = int(header["year"])
    if (f"{year}-Q{header['quarter']}" != period_id or int(header["prior"]) != year - 1
            or int(header["year_total"]) != year or int(header["prior_total"]) != year - 1):
        return {}
    found = {}
    for metric in RATIOS.get(company_id, ()):
        row = re.search(LABELS[metric] + r"(?:\s+[1-4](?=\s))?" + _GAP + _CELL + _GAP + _CELL + _GAP + _CHANGE + _GAP + _CELL + _GAP + _CELL,
                        header["body"], re.IGNORECASE)
        if row:
            found[metric] = (*(float(value) for value in row.groups()), row.group(0))
    return found


def _rejection(company: str, metric: str, period: str, quarter: float, total: float, published: dict[tuple, float]) -> str | None:
    """A cumulative ratio is a weighted average of its quarters: it must lie between their extremes."""
    if published.get((company, metric, period)) is None or abs(published[company, metric, period] - quarter) > 0.051:
        return f"quarter_differs_from_published ({quarter} vs {published.get((company, metric, period))})"
    quarters = [published.get((company, metric, f"{period[:4]}-Q{number}")) for number in range(1, int(period[-1]) + 1)]
    if None in quarters:
        return "quarter_missing_for_the_check"
    if not min(quarters) - 0.1 <= total <= max(quarters) + 0.1:
        return f"year_to_date_outside_its_quarters ({total} vs {quarters})"
    return None


def missing_reports(gold: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Latest published quarter of each issuer (Q2 to Q4) whose cumulative ratios are not all published yet."""
    gold = list(gold)
    stored = {row["observation_id"] for row in gold if row.get("validation_status") == STATUS}
    result = []
    for company, metrics in RATIOS.items():
        rows = [row for row in gold if row.get("company_id") == company and row.get("metric_id") == "combined_ratio"
                and row.get("validation_status") == "validated_quarterly"]
        latest = max(rows, key=lambda row: row["period_id"], default=None)
        if latest and not latest["period_id"].endswith("Q1") and any(
                f"{company}-{latest['period_id']}-YTD-{metric}" not in stored for metric in metrics):
            result.append(latest)
    return result


def build_rows(gold: Iterable[dict[str, Any]], read: Callable[[dict[str, Any]], str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(Gold rows, one decision per ratio); ``read`` returns the stored text of the report behind a published row."""
    gold = list(gold)
    published = {(row["company_id"], row["metric_id"], row["period_id"]): float(row["value"]) for row in gold
                 if row.get("validation_status") == "validated_quarterly" and row.get("value") is not None}
    rows, decisions = [], []
    for report in missing_reports(gold):
        company, period = report["company_id"], report["period_id"]
        try:
            found = extract_year_to_date(company, read(report), period)
        except Exception as error:  # one unreadable report must not hide the other issuer's
            decisions.append({"company_id": company, "period_id": period, "decision": "rejected", "reason": f"read_failed: {type(error).__name__}"})
            continue
        for metric in RATIOS[company]:
            if metric not in found:
                decisions.append({"company_id": company, "period_id": period, "metric_id": metric, "decision": "rejected",
                                  "reason": "year_to_date_column_not_found"})
                continue
            quarter, prior_quarter, total, prior_total, excerpt = found[metric]
            prior_period = f"{int(period[:4]) - 1}{period[4:]}"
            for label, own, value in ((period, quarter, total), (prior_period, prior_quarter, prior_total)):
                reason = _rejection(company, metric, label, own, value, published)
                decisions.append({"company_id": company, "period_id": f"{label}-YTD", "metric_id": metric, "value": value,
                                  "decision": "rejected" if reason else "accepted", "reason": reason})
                if reason:
                    continue
                closing = period_end(label).isoformat()
                rows.append({
                    "observation_id": f"{company}-{label}-YTD-{metric}", "company_id": company, "metric_id": metric,
                    "period_id": f"{label}-YTD", "value": value, "unit": "PERCENT", "period_end": closing,
                    "calendar_basis": CALENDAR_BASIS[company], "disclosure_scope": DISCLOSURE_SCOPE[company],
                    "source_url": report["source_url"], "source_document_hash": report["source_document_hash"],
                    "validation_status": STATUS,
                    "evidence_json": json.dumps({"basis": "year_to_date", "period_excerpt": excerpt, "reviewed_by": "automatic-checks-v1",
                                                 "checks": ["period_columns", "quarter_matches_published", "between_its_quarters"]}, sort_keys=True),
                })
    return rows, decisions
