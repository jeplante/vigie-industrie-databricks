"""Unusual year-over-year movements and withheld values, as two-sentence French messages.

Written by the operations monitor to ``workspace.vigie.vigie_alerts``: the App shows the active rows and any
other reader can send the ones whose ``first_seen_at`` is new. A movement is information about an insurer, never
an operational failure, so it does not fail the monitor.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import re
from statistics import median
from typing import Any, Iterable, Mapping

RATIOS = {"core_roe", "licat_ratio", "combined_ratio", "claims_ratio", "expense_ratio"}
# Profit or loss: the only metrics whose change of sign has a meaning.
RESULTS = {"net_income", "core_earnings", "operating_income", "core_eps"}
# Three scaled median deviations from the issuer's own yearly changes, and a floor so that a very stable series
# does not alert on noise. On the history to 2026-Q3: 31 alerts for 367 changes tested (51 at 2.0, 24 at 4.0).
DEVIATIONS = 3.0
MINIMUM_CHANGE_PERCENT = 20.0
MINIMUM_CHANGE_POINTS = 5.0
MINIMUM_HISTORY = 4
# Other metrics named in the second sentence; ``details_json`` always holds them all.
OTHERS_NAMED = 2

COMPANY_NAMES = {"MFC": "Manuvie", "SLF": "Sun Life", "GWO": "Great-West Lifeco", "IAG": "iA Groupe financier",
                 "IFC": "Intact", "AV": "Aviva Canada", "TD": "TD Assurance", "DFY": "Definity"}
# Label and order of importance in a message.
METRICS = {
    "net_income": "résultat net", "core_earnings": "résultat de base", "operating_income": "résultat net opérationnel",
    "combined_ratio": "ratio combiné", "licat_ratio": "ratio LICAT", "core_eps": "BPA de base", "core_roe": "ROE de base",
    "claims_ratio": "ratio de sinistres", "expense_ratio": "ratio de frais", "insurance_revenue": "produits d’assurance",
    "assets_under_management": "actifs sous gestion", "assets_under_administration": "actifs sous gestion et administration",
    "total_client_assets": "actifs totaux des clients",
}
ALERTS_SCHEMA = ("alert_id string,kind string,universe string,company_id string,period_id string,message string,"
                 "details_json string,active boolean,first_seen_at timestamp,last_seen_at timestamp")


@dataclass(frozen=True)
class VigieAlert:
    alert_id: str
    kind: str  # "ecart" | "valeur_bloquee"
    universe: str  # "vie" | "dommages"
    company_id: str
    period_id: str
    message: str
    details_json: str


def _number(value: float, digits: int, sign: bool = False) -> str:
    return f"{value:{'+' if sign else ''},.{digits}f}".replace(",", "\u202f").replace(".", ",").replace("-", "−")


def _amount(metric_id: str, value: float) -> str:
    if metric_id in RATIOS:
        return f"{_number(value, 1)} %"
    if metric_id == "core_eps":
        return f"{_number(value, 2)} $"
    if metric_id == "total_client_assets":
        return f"{_number(value, 2)} T$"
    if metric_id.startswith("assets_"):
        return f"{_number(value, 1 if abs(value) < 100 else 0)} G$"
    return f"{_number(value, 3)} G$"


def _change(metric_id: str, value: float) -> str:
    return f"{_number(value, 1, sign=True)} {'points' if metric_id in RATIOS else '%'}"


def _quarter(period_id: str) -> str:
    return f"T{period_id[-1]} {period_id[:4]}"


def _yearly_change(metric_id: str, value: float, previous: float | None) -> float | None:
    if previous is None:
        return None
    if metric_id in RATIOS:
        return value - previous
    return (value / previous - 1) * 100 if previous > 0 else None


def _triggers(metric_id: str, values: Mapping[str, float], period: str) -> dict[str, Any] | None:
    """Details of an unusual movement of this metric for ``period``, else None."""
    def before(quarter: str) -> str:
        return f"{int(quarter[:4]) - 1}{quarter[4:]}"

    previous = values.get(before(period))
    if previous is None:
        return None
    value, change = values[period], _yearly_change(metric_id, values[period], previous)
    to_loss = metric_id in RESULTS and previous >= 0 > value
    history = [past for quarter in values if quarter < period
               if (past := _yearly_change(metric_id, values[quarter], values.get(before(quarter)))) is not None]
    usual = median(history) if len(history) >= MINIMUM_HISTORY else None
    unusual = False
    if usual is not None and change is not None:
        spread = 1.4826 * median(abs(past - usual) for past in history)
        floor = MINIMUM_CHANGE_POINTS if metric_id in RATIOS else MINIMUM_CHANGE_PERCENT
        unusual = abs(change) >= floor and abs(change - usual) > DEVIATIONS * spread
    if not (to_loss or unusual):
        return None
    return {"metric_id": metric_id, "value": value, "previous_period_id": before(period), "previous_value": previous,
            "change": change, "usual_change": usual, "profit_to_loss": to_loss}


def _movement_message(company_id: str, period: str, triggers: list[dict[str, Any]]) -> str:
    first, others = triggers[0], triggers[1:]
    metric = first["metric_id"]
    if first["profit_to_loss"]:
        lead = (f"{METRICS[metric]} passé d’un profit de {_amount(metric, first['previous_value'])} à une perte de "
                f"{_amount(metric, abs(first['value']))} en un an")
    else:
        lead = f"{METRICS[metric]} à {_amount(metric, first['value'])}, {_change(metric, first['change'])} sur un an"
    if others:
        items = []
        for item in others[:OTHERS_NAMED]:
            change = "devenu une perte" if item["profit_to_loss"] else _change(item["metric_id"], item["change"])
            items.append(f"{METRICS[item['metric_id']]} {_amount(item['metric_id'], item['value'])} ({change})")
        second = "Aussi hors de l’ordinaire : " + "; ".join(items)
        if len(others) > OTHERS_NAMED:
            rest = len(others) - OTHERS_NAMED
            second += f"; et {rest} autre{'s' if rest > 1 else ''} indicateur{'s' if rest > 1 else ''}"
    elif first["usual_change"] is not None:
        second = f"Sa variation annuelle médiane est de {_change(metric, first['usual_change'])}"
    else:
        second = "L’historique est trop court pour situer ce mouvement"
    return f"{COMPANY_NAMES.get(company_id, company_id)}, {_quarter(period)} : {lead}. {second}."


def movement_alerts(rows: Iterable[Mapping[str, Any]], universe: str) -> list[VigieAlert]:
    """At most one alert per issuer, for its latest published quarter."""
    companies: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        metric, period = str(row.get("metric_id")), str(row.get("period_id"))
        if metric in METRICS and re.fullmatch(r"20\d{2}-Q[1-4]", period) and row.get("value") is not None:
            companies.setdefault(str(row["company_id"]), {}).setdefault(metric, {})[period] = float(row["value"])
    alerts = []
    for company, metrics in sorted(companies.items()):
        period = max(quarter for values in metrics.values() for quarter in values)
        triggers = [found for metric in METRICS if period in metrics.get(metric, {})
                    if (found := _triggers(metric, metrics[metric], period))]
        triggers.sort(key=lambda item: not item["profit_to_loss"])
        if triggers:
            alerts.append(VigieAlert(f"ecart-{company}-{period}", "ecart", universe, company, period,
                                     _movement_message(company, period, triggers), json.dumps(triggers, sort_keys=True)))
    return alerts


def blocked_alerts(blocked: Iterable[Mapping[str, Any]], universe: str = "vie") -> list[VigieAlert]:
    """One alert per withheld value."""
    alerts = []
    for row in blocked:
        company, metric, period, value = str(row["company_id"]), str(row["metric_id"]), str(row["period_id"]), float(row["value"])
        message = (f"{COMPANY_NAMES.get(company, company)}, {_quarter(period)} : valeur de {_amount(metric, value)} lue pour "
                   f"« {METRICS.get(metric, metric)} », incohérente avec l’historique, donc non publiée. "
                   "La dernière valeur fiable reste affichée jusqu’à vérification dans le rapport officiel.")
        details = [{"metric_id": metric, "value": value, "reason": row.get("reason"), "source_url": row.get("source_url")}]
        alerts.append(VigieAlert(f"valeur_bloquee-{company}-{period}-{metric}", "valeur_bloquee", universe, company, period,
                                 message, json.dumps(details, sort_keys=True)))
    return alerts


def alert_rows(alerts: Iterable[VigieAlert], stored: Iterable[Mapping[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Rows to merge: every current alert (first date kept) and the stored active ones that have ended."""
    known = {row["alert_id"]: row for row in stored}
    rows = [{**asdict(alert), "active": True, "last_seen_at": now,
             "first_seen_at": known[alert.alert_id]["first_seen_at"] if alert.alert_id in known else now} for alert in alerts]
    current = {row["alert_id"] for row in rows}
    return rows + [{**row, "active": False, "last_seen_at": now} for key, row in known.items()
                   if key not in current and row["active"]]
