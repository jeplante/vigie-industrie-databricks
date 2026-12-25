"""Presentation-only renderer for the published insurer comparison."""
from __future__ import annotations

from html import escape
import json
import re
from typing import Any

from shared_ui import (
    BRAND,
    company_columns_table,
    delta_badge,
    empty_cell,
    format_value,
    header_cell,
    row_header_cell,
    row_open,
    table_shell,
    value_cell,
)

# Life-universe view of the shared brand registry (name, colour), kept as a
# module constant for backward compatibility with existing imports and tests.
COMPANIES = {company_id: BRAND[company_id] for company_id in ("MFC", "SLF", "GWO", "IAG")}
METRICS = (
    ("core_eps", "BPA activités de base", "per_share"),
    ("core_earnings", "Résultat des activités de base", "billion"),
    ("net_income", "Résultat net", "billion"),
    (("licat_ratio", "solvency_ratio"), "Ratio LICAT / solvabilité", "percent"),
    (("assets_under_management", "assets_under_administration", "total_client_assets"), "Actifs gérés / administrés", "assets"),
    ("core_roe", "Rendement des capitaux propres de base", "percent"),
)
HELP = {
    "BPA activités de base": "Bénéfice de base par action, en dollars canadiens.",
    "Résultat des activités de base": "Résultat des activités de base, en milliards de dollars canadiens.",
    "Résultat net": "Résultat net attribuable aux actionnaires, en milliards de dollars canadiens.",
    "Ratio LICAT / solvabilité": "Ratio de capital ou de solvabilité déclaré par l’assureur, en pourcentage.",
    "Actifs gérés / administrés": "Mesure d’actifs propre à chaque assureur : gestion, administration ou actifs clients.",
    "Rendement des capitaux propres de base": "Rendement des capitaux propres de base, en pourcentage.",
}

# Readable names for the history selector; the comparison groups the capital and asset measures.
METRIC_LABELS = {
    "core_eps": "BPA activités de base",
    "core_earnings": "Résultat des activités de base",
    "net_income": "Résultat net",
    "core_roe": "Rendement des capitaux propres de base",
    "licat_ratio": "Ratio LICAT",
    "solvency_ratio": "Ratio de solvabilité",
    "assets_under_management": "Actifs sous gestion",
    "assets_under_administration": "Actifs sous gestion et administration",
    "total_client_assets": "Actifs totaux des clients",
}


def metric_label(metric_id: str) -> str:
    return METRIC_LABELS.get(metric_id, metric_id)


QUARTER_PATTERN = re.compile(r"^(?P<year>20[0-9]{2})-Q(?P<quarter>[1-4])$")

QUARTER, YEAR_TO_DATE = "Trimestre", "Cumul annuel"
# Flows summed over the year; per-share and return ratios cannot be summed exactly, so they read N/A in a
# year-to-date view. Capital ratios and assets are end-of-period values and stay as published.
YEAR_TO_DATE_SUMMED = ("core_earnings", "net_income")
YEAR_TO_DATE_NOT_ADDITIVE = ("core_eps", "core_roe")


def latest_quarter_period(
    all_rows: dict[str, list[dict[str, Any]]],
    additional_periods: list[str] | None = None,
) -> str | None:
    """Return one explicit latest quarterly period; annual periods never qualify."""
    periods = {
        str(row.get("current_period_id"))
        for rows in all_rows.values()
        for row in rows
        if QUARTER_PATTERN.fullmatch(str(row.get("current_period_id") or ""))
    }
    periods.update(
        period for period in (additional_periods or []) if QUARTER_PATTERN.fullmatch(str(period))
    )
    return max(periods) if periods else None


def rows_for_period(
    all_rows: dict[str, list[dict[str, Any]]], period_id: str | None
) -> dict[str, list[dict[str, Any]]]:
    """Do not substitute an older KPI when the target-quarter value is absent."""
    return {
        company: [row for row in rows if row.get("current_period_id") == period_id]
        for company, rows in all_rows.items()
    }


def withheld_rows(all_rows: dict[str, list[dict[str, Any]]], alerts: list[dict[str, Any]],
                  period_id: str | None) -> dict[tuple[str, str], dict[str, Any]]:
    """Last reliable row of each KPI whose value for this quarter was withheld by the automatic check."""
    result = {}
    for alert in alerts:
        if alert.get("kind") != "valeur_bloquee" or alert.get("period_id") != period_id:
            continue
        for detail in json.loads(alert.get("details_json") or "[]"):
            row = _metric_row(all_rows.get(alert["company_id"], []), detail["metric_id"])
            if row and row.get("current_period_id") != period_id:
                result[alert["company_id"], detail["metric_id"]] = row
    return result


def expected_yoy_period(period_id: str | None) -> str | None:
    match = QUARTER_PATTERN.fullmatch(str(period_id or ""))
    if not match:
        return None
    return f"{int(match['year']) - 1}-Q{match['quarter']}"


def ytd_label(period_id: str | None) -> str:
    """``2026-Q3`` -> ``T1–T3 2026``; ``2026-Q1`` -> ``T1 2026``."""
    match = QUARTER_PATTERN.fullmatch(str(period_id or ""))
    if not match:
        return ""
    quarter = int(match["quarter"])
    return f"T1 {match['year']}" if quarter == 1 else f"T1–T{quarter} {match['year']}"


def year_to_date_total(history: list[dict[str, Any]], company_id: str, metric_id: str, period_id: str | None) -> float | None:
    """Sum of Q1..Qn of the year of ``period_id``; ``None`` if any of those quarters has no validated value."""
    match = QUARTER_PATTERN.fullmatch(str(period_id or ""))
    if not match:
        return None
    values = {
        row["period_id"]: row.get("value") for row in history
        if row.get("company_id") == company_id and row.get("metric_id") == metric_id
    }
    quarters = [values.get(f"{match['year']}-Q{number}") for number in range(1, int(match["quarter"]) + 1)]
    if any(value is None for value in quarters):
        return None
    return sum(float(value) for value in quarters)


def year_to_date_rows(
    rows_by_company: dict[str, list[dict[str, Any]]],
    history_by_metric: dict[str, list[dict[str, Any]]],
    period_id: str | None,
) -> dict[str, list[dict[str, Any]]]:
    """Published rows re-expressed year to date: earnings summed, ratios per share and ROE left out (N/A)."""
    previous_period = expected_yoy_period(period_id)
    result: dict[str, list[dict[str, Any]]] = {}
    for company_id, rows in rows_by_company.items():
        converted = []
        for row in rows:
            metric_id = row.get("metric_id")
            if metric_id in YEAR_TO_DATE_NOT_ADDITIVE:
                continue
            if metric_id not in YEAR_TO_DATE_SUMMED:
                converted.append(row)
                continue
            history = history_by_metric.get(metric_id, [])
            current = year_to_date_total(history, company_id, metric_id, period_id)
            if current is None:
                continue
            previous = year_to_date_total(history, company_id, metric_id, previous_period)
            change = (current - previous) / abs(previous) if previous not in (None, 0) else None
            direction = None if change is None else "up" if change > 0 else "down" if change < 0 else "flat"
            converted.append({
                "metric_id": metric_id, "current_period_id": period_id, "previous_period_id": previous_period,
                "current_value": current, "previous_value": previous, "change_pct": change, "direction": direction,
            })
        result[company_id] = converted
    return result


def _metric_row(rows: list[dict[str, Any]], selector: str | tuple[str, ...]) -> dict[str, Any] | None:
    metric_ids = (selector,) if isinstance(selector, str) else selector
    return next((row for metric_id in metric_ids for row in rows if row.get("metric_id") == metric_id), None)


def _delta(row: dict[str, Any], kind: str) -> tuple[str, str, str]:
    expected_period = expected_yoy_period(row.get("current_period_id"))
    if not expected_period or row.get("previous_period_id") != expected_period:
        return "N/A", "flat", f"vs {expected_period}" if expected_period else ""
    direction = row.get("direction")
    if not direction: return "N/A", "flat", f"vs {expected_period}"
    change = row.get("change_value") if kind == "percent" else row.get("change_pct")
    if change is None: return "N/A", "flat", f"vs {expected_period}"
    text = f"{float(change):+.1f} pp" if kind == "percent" else f"{float(change) * 100:+.1f} %"
    symbol = "▲" if direction == "up" else "▼" if direction == "down" else "•"
    tone = "up" if direction == "up" else "down" if direction == "down" else "flat"
    previous_period = row.get("previous_period_id")
    return f"{symbol} {text}", tone, f"vs {previous_period}" if previous_period else ""


def life_cells(all_rows: dict[str, list[dict[str, Any]]], basis: str = QUARTER,
               withheld: dict[tuple[str, str], dict[str, Any]] | None = None) -> dict[str, list[str]]:
    """Indicator label -> one rendered cell per company (MFC, SLF, GWO, IAG), N/A where nothing is published."""
    cells: dict[str, list[str]] = {}
    for selector, label, kind in METRICS:
        row_cells = []
        for company_id in COMPANIES:
            row = _metric_row(all_rows.get(company_id, []), selector)
            if not row:
                metric_ids = (selector,) if isinstance(selector, str) else selector
                last = next((withheld[company_id, metric] for metric in metric_ids if (company_id, metric) in (withheld or {})), None)
                if last:  # never passed off as the current quarter: its own period and the reason are written
                    row_cells.append(value_cell(
                        format_value(last.get("current_value"), kind, last.get("metric_id", "")),
                        delta_html=f"<span class='comparison-note'>{escape(str(last['current_period_id']))}, nouveau trimestre en vérification</span>",
                    ))
                else:
                    row_cells.append(empty_cell())
                continue
            delta, tone, delta_period = _delta(row, kind)
            if basis == YEAR_TO_DATE and row.get("metric_id") in YEAR_TO_DATE_SUMMED:
                delta_period = f"vs {ytd_label(expected_yoy_period(row.get('current_period_id')))}"
            value = format_value(row.get("current_value"), kind, row.get("metric_id", ""))
            row_cells.append(value_cell(
                value,
                period=row.get("current_period_id"),
                delta_html=delta_badge(delta, tone, delta_period) if delta else "",
            ))
        cells[label] = row_cells
    return cells


def comparison_html(all_rows: dict[str, list[dict[str, Any]]], basis: str = QUARTER,
                    withheld: dict[tuple[str, str], dict[str, Any]] | None = None) -> str:
    """Render the comparison with one column per company, from already published rows."""
    suffix = {}
    for company_id in COMPANIES:
        period = next((row.get("current_period_id") for row in all_rows.get(company_id, []) if row.get("current_period_id")), None)
        shown = ytd_label(period) if basis == YEAR_TO_DATE and period else period
        suffix[company_id] = f"{company_id}.{shown}" if shown else company_id
    rows = [(label, HELP[label], cells) for label, cells in life_cells(all_rows, basis, withheld).items()]
    return company_columns_table(list(COMPANIES), rows, suffix)
