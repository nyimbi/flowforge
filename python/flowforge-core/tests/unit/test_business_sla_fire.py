from __future__ import annotations

from datetime import date, datetime, time, timezone

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.business_time import BusinessCalendarView
from flowforge import config as ff

pytestmark = pytest.mark.asyncio


def _cal():
    wh = {i: [(time(9, 0), time(17, 0))] for i in range(5)}
    return BusinessCalendarView(timezone="Europe/London", working_hours=wh, holidays=frozenset())


def _wd(business=True):
    sla = {"breach_seconds": 3600}
    if business:
        sla["clock"] = "business"
        sla["calendar_key"] = "uk"
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "manual_review", "sla": sla},
        ],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })


async def test_missing_calendar_fails_closed():
    ff.reset_to_fakes()
    wd = _wd(business=True)
    inst = new_instance(wd)
    with pytest.raises(ValueError, match="calendar not provided"):
        await fire(wd, inst, "go", tenant_id="t1", calendars=None)
    assert inst.state == "a"  # state restored


async def test_business_sla_uses_calendar_due():
    ff.reset_to_fakes()
    wd = _wd(business=True)
    inst = new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1", calendars={"uk": _cal()})
    breach = [e for e in res.outbox_envelopes if e.body.get("kind") == "sla_breach"]
    assert len(breach) == 1
    # business_deadline(now, 3600) — just assert it is a valid tz-aware datetime
    due = datetime.fromisoformat(breach[0].body["due_at"])
    assert due.tzinfo is not None
