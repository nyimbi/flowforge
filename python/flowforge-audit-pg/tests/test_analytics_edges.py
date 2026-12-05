"""Analytics queries: ``since`` filters and empty-result shapes.

Same session-shaped fixtures as test_analytics.py. They check the SQL
parameters that the time window produces and the return value when the
query matches no rows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from flowforge_audit_pg.analytics import (
	cycle_time_stats,
	instance_funnel,
	sla_compliance_rate,
	state_dwell_stats,
	transition_frequency,
)

SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _session(row=None):
	session = MagicMock()
	result = MagicMock()
	result.fetchone.return_value = row
	result.mappings.return_value.all.return_value = []
	session.execute = AsyncMock(return_value=result)
	return session


def _params(session) -> dict:
	return session.execute.call_args.args[1]


async def test_cycle_time_applies_since_and_reports_zero_on_no_rows():
	session = _session(row=None)
	out = await cycle_time_stats(session, "t1", "claim", since=SINCE)
	assert out == {"instance_count": 0}
	assert _params(session)["since"] == SINCE


async def test_cycle_time_omits_since_parameter_when_absent():
	session = _session(row=None)
	await cycle_time_stats(session, "t1", "claim")
	assert "since" not in _params(session)


async def test_state_dwell_applies_since_and_reports_zero_on_no_rows():
	session = _session(row=None)
	out = await state_dwell_stats(session, "t1", "claim", "review", since=SINCE)
	assert out == {"instance_count": 0, "state": "review"}
	assert _params(session)["since"] == SINCE


async def test_transition_frequency_applies_since():
	session = _session()
	out = await transition_frequency(session, "t1", "claim", since=SINCE)
	assert out == []
	assert _params(session)["since"] == SINCE


async def test_sla_compliance_applies_since_and_reports_empty_window():
	session = _session(row=None)
	out = await sla_compliance_rate(session, "t1", "claim", "review", 3600, since=SINCE)
	assert out == {"state": "review", "total": 0, "compliant": 0, "compliance_rate": None}
	assert _params(session)["since"] == SINCE


async def test_sla_compliance_treats_zero_total_row_as_empty_window():
	row = MagicMock()
	row.total = 0
	session = _session(row=row)
	out = await sla_compliance_rate(session, "t1", "claim", "review", 3600)
	assert out["total"] == 0
	assert out["compliance_rate"] is None


async def test_instance_funnel_applies_since():
	session = _session()
	out = await instance_funnel(session, "t1", "claim", ["intake", "review"], since=SINCE)
	assert [row["state"] for row in out] == ["intake", "review"]
	assert all(row["count"] == 0 for row in out)
	assert _params(session)["since"] == SINCE

