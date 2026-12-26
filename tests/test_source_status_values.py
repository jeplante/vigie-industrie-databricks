from datetime import UTC, date, datetime
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from source_status import format_time, validation_row  # noqa: E402


@pytest.mark.parametrize("value, shown", [
    (float("nan"), "—"), (None, "—"), (date(2026, 11, 4), "2026-11-04"), ("2026-11-04", "2026-11-04"),
    (datetime(2026, 11, 4, 2, 0, tzinfo=UTC), "2026-11-03 21:00"), ("2026-11-04T02:00:00Z", "2026-11-03 21:00")])
def test_dates_keep_their_day_and_missing_values_are_a_dash(value, shown):
    assert format_time(value) == shown


def test_a_run_that_published_nothing_says_which_and_what_is_shown():
    assert validation_row({"quality_status": "current"}) is None and validation_row(None) is None
    row = validation_row({"quality_status": "stale", "observed_at": "2026-11-04T12:00:00Z"})
    assert row.level == "warn" and "2026-11-04 07:00 : aucune nouvelle valeur publiée" in row.text
