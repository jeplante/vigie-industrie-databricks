"""Plausibility of a new value against the issuer's published history, and the reviewed exceptions."""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

import yaml

# A quarter whose amount is more than this factor away from both the issuer's same quarter last year and
# its previous quarter is far more likely a units or label error (millions read as billions, a footnote
# read as a value) than a real result. Agreement with either reference is enough: a catastrophe quarter
# is far from the previous quarter but close to the same quarter last year.
AMOUNT_FACTOR = 5.0
# Below this size (CAD billions) an amount is too small for a ratio test to mean anything.
AMOUNT_FLOOR = 0.05
# A quarterly ratio rarely moves more than this against both references; a severe catastrophe quarter fits.
RATIO_SWING_PP = 25.0
APPROVED_VALUES_FILE = "finance_approved_values.yaml"


def previous_period(period_id: str) -> str:
    year, quarter = int(period_id[:4]), int(period_id[-1])
    return f"{year}-Q{quarter - 1}" if quarter > 1 else f"{year - 1}-Q4"


def _references(candidate: Mapping[str, Any], published: Iterable[Mapping[str, Any]]) -> list[float]:
    """Same quarter last year and previous quarter of the same issuer and metric, when published."""
    period = candidate["period_id"]
    wanted = {f"{int(period[:4]) - 1}{period[4:]}", previous_period(period)}
    return [float(row["value"]) for row in published
            if row.get("company_id") == candidate["company_id"] and row.get("metric_id") == candidate["metric_id"]
            and row.get("period_id") in wanted and row.get("value") is not None]


def inconsistent_with_history(candidate: Mapping[str, Any], published: Iterable[Mapping[str, Any]]) -> str | None:
    """Reason when the value is implausible against every available reference, else None."""
    value, references = float(candidate["value"]), _references(candidate, published)
    if not references:
        return None
    if candidate.get("unit") == "PERCENT":
        if all(abs(value - reference) > RATIO_SWING_PP for reference in references):
            return f"ratio_inconsistent_with_history ({value} vs {references})"
        return None
    size = max(abs(value), AMOUNT_FLOOR)
    if all(not 1 / AMOUNT_FACTOR <= size / max(abs(reference), AMOUNT_FLOOR) <= AMOUNT_FACTOR for reference in references):
        return f"amount_inconsistent_with_history ({value} vs {references})"
    return None


def load_approved_values(config_directory: Path) -> dict[str, float]:
    """Values confirmed by a person in the official report: observation_id -> the exact value released."""
    path = Path(config_directory) / APPROVED_VALUES_FILE
    if not path.is_file():
        return {}
    approved: dict[str, float] = {}
    for entry in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("approved_values") or []:
        missing = [field for field in ("observation_id", "value", "approved_on", "reason") if entry.get(field) in (None, "")]
        if missing:
            raise ValueError(f"{APPROVED_VALUES_FILE}: missing {', '.join(missing)}")
        approved[str(entry["observation_id"])] = float(entry["value"])
    return approved


def is_approved(candidate: Mapping[str, Any], approved: Mapping[str, float]) -> bool:
    value = approved.get(str(candidate.get("observation_id")))
    return value is not None and math.isclose(value, float(candidate["value"]), rel_tol=1e-6)


def split_suspicious(
    candidates: Iterable[dict[str, Any]], published: Iterable[Mapping[str, Any]], approved: Mapping[str, float]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(publishable candidates, withheld ones with their ``reason``); one bad value never withholds the others."""
    published = list(published)
    kept, blocked = [], []
    for candidate in candidates:
        quarterly = re.fullmatch(r"20\d{2}-Q[1-4]", str(candidate.get("period_id") or ""))
        reason = inconsistent_with_history(candidate, published) if quarterly else None
        if reason and not is_approved(candidate, approved):
            blocked.append({**candidate, "reason": reason})
        else:
            kept.append(candidate)
    return kept, blocked
