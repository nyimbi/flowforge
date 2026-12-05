from __future__ import annotations

from datetime import datetime, time, timezone

from flowforge.engine.business_time import (
    BusinessCalendarEmpty,
    BusinessCalendarView,
    business_deadline,
)


def _cal():
    wh = {i: [(time(9, 0), time(17, 0))] for i in range(5)}
    return BusinessCalendarView(timezone="Europe/London", working_hours=wh, holidays=frozenset())


def _dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def test_zero_seconds():
    cal = _cal()
    r = business_deadline(_dt("2026-06-01T10:00:00Z"), 0, cal)
    assert r == _dt("2026-06-01T10:00:00Z")


def test_within_day():
    cal = _cal()
    r = business_deadline(_dt("2026-06-01T10:00:00Z"), 3600, cal)
    assert r == _dt("2026-06-01T11:00:00Z"), r


def test_spills_to_next_day():
    cal = _cal()
    r = business_deadline(_dt("2026-06-01T16:00:00Z"), 3600, cal)
    assert r == _dt("2026-06-02T09:00:00Z"), r


def test_skips_weekend():
    cal = _cal()
    r = business_deadline(_dt("2026-06-05T16:00:00Z"), 7200, cal)
    assert r == _dt("2026-06-08T10:00:00Z"), r


def test_skips_holiday():
    cal = _cal()
    cal2 = BusinessCalendarView(timezone="Europe/London", working_hours=cal.working_hours, holidays=frozenset([__import__("datetime").date(2026, 6, 2)]))
    r = business_deadline(_dt("2026-06-01T16:00:00Z"), 3600, cal2)
    assert r == _dt("2026-06-03T09:00:00Z"), r


def test_empty_calendar():
    cal = BusinessCalendarView(timezone="Europe/London", working_hours={}, holidays=frozenset())
    with __import__("pytest").raises(BusinessCalendarEmpty):
        business_deadline(_dt("2026-06-01T10:00:00Z"), 3600, cal)
