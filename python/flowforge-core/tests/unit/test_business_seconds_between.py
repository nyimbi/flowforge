from __future__ import annotations

from datetime import datetime, time, timezone

from flowforge.engine.business_time import BusinessCalendarView, business_seconds_between


def _cal():
    wh = {i: [(time(9, 0), time(17, 0))] for i in range(5)}
    return BusinessCalendarView(timezone="Europe/London", working_hours=wh, holidays=frozenset())


def test_business_seconds_between():
    cal = _cal()
    start = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)   # Mon 10:00 BST
    end = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)   # Mon 13:00 BST
    assert business_seconds_between(start, end, cal) == 3 * 3600


def test_business_seconds_between_weekend():
    cal = _cal()
    start = datetime(2026, 6, 5, 15, 0, tzinfo=timezone.utc)  # Fri 16:00 BST
    end = datetime(2026, 6, 8, 9, 0, tzinfo=timezone.utc)     # Mon 10:00 BST
    assert business_seconds_between(start, end, cal) == 7200
