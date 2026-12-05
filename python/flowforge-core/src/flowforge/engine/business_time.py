"""Pure business-time deadline (M1, U1-3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class BusinessCalendarView:
	timezone: str
	working_hours: dict[int, list[tuple[time, time]]]
	holidays: frozenset[date] = field(default_factory=frozenset)


class BusinessCalendarEmpty(ValueError):
	pass


class BusinessDeadlineUnreachable(ValueError):
	pass


def business_deadline(start: datetime, seconds: int, calendar: BusinessCalendarView) -> datetime:
	if seconds == 0:
		return start
	# check empty
	any_window = any(w for w in calendar.working_hours.values())
	if not any_window:
		raise BusinessCalendarEmpty("calendar has no working windows")
	zone = ZoneInfo(calendar.timezone)
	cursor = start.astimezone(zone)
	limit = cursor + timedelta(days=3660)
	d = cursor.date()
	while cursor < limit:
		if d in calendar.holidays:
			d = d + timedelta(days=1)
			cursor = datetime.combine(d, time.min, tzinfo=zone)
			continue
		windows = sorted(calendar.working_hours.get(d.weekday(), []))
		progressed = False
		for ws, we in windows:
			wstart = datetime.combine(d, ws, tzinfo=zone)
			wend = datetime.combine(d, we, tzinfo=zone)
			if wend <= cursor:
				continue
			begin = max(wstart, cursor)
			avail = int((wend - begin).total_seconds())
			if avail >= seconds:
				return (begin + timedelta(seconds=seconds)).astimezone(timezone.utc)
			seconds -= avail
			cursor = wend
			progressed = True
		if not progressed and not windows:
			# no windows this day
			pass
		d = d + timedelta(days=1)
		cursor = datetime.combine(d, time.min, tzinfo=zone)
	raise BusinessDeadlineUnreachable("deadline not reachable within 3660 days")
