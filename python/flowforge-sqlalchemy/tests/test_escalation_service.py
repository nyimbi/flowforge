from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowEscalationRun


class FakeOutbox:
    def __init__(self):
        self.sent = []

    async def dispatch(self, env):
        self.sent.append(env)


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_run_escalations_records_runs(sf):
    from flowforge_scheduler.service import SchedulerService

    outbox = FakeOutbox()
    svc = SchedulerService(sf, outbox)
    esc = Escalation(
        trigger=EscalationTrigger(kind="sla_breach", state="a"),
        actions=[EscalationAction(kind="notify")],
        level=1,
        after_seconds=0,
    )
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    n = await svc.run_escalations(
        instance_id="i1", state="a", seq=1, trigger_kind="sla_breach",
        breach_due_at=due, now=due, escalations=[esc], tenant_id="t1",
    )
    assert n == 1
    assert len(outbox.sent) == 1
    assert outbox.sent[0].dedupe_key.startswith("esc:i1:1:")
    async with sf() as s:
        res = await s.execute(select(WorkflowEscalationRun))
        assert len(res.scalars().all()) == 1
