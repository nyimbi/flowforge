from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.task_inbox import HumanTaskSpec, TaskInvalid, TaskNotAllowed, TaskConflict
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox



@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _spec(state="review"):
    return HumanTaskSpec(instance_id="i1", tenant_id="t1", def_key="d", state=state, seq=1, title="R", form_spec_id=None, allowed_events=["approve", "reject"], form_values={}, due_at=None, candidate_ids=["owner"])


@pytest.mark.asyncio
async def test_delegate_refused_past_until(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="other", to_principal_id="u2", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_delegate_over_14_days_refused(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskInvalid):
        await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="owner", to_principal_id="u2", until=datetime.now(timezone.utc) + timedelta(days=15), now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_delegate_can_complete_within_window(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="owner", to_principal_id="delegate", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))
    v = await inbox.complete(task_id=tid, tenant_id="t1", principal_id="delegate", decision="approve", values={}, now=datetime.now(timezone.utc))
    assert v.status == "completed"


@pytest.mark.asyncio
async def test_invalid_decision_422(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskInvalid) as e:
        await inbox.complete(task_id=tid, tenant_id="t1", principal_id="owner", decision="maybe", values={}, now=datetime.now(timezone.utc))
    assert e.value.errors[0].field == "decision" and e.value.errors[0].code == "enum"


@pytest.mark.asyncio
async def test_double_complete_is_idempotent(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    await inbox.complete(task_id=tid, tenant_id="t1", principal_id="owner", decision="approve", values={}, now=datetime.now(timezone.utc))
    replay = await inbox.complete(task_id=tid, tenant_id="t1", principal_id="owner", decision="approve", values={}, now=datetime.now(timezone.utc))
    assert replay.status == "completed" and replay.id == tid


@pytest.mark.asyncio
async def test_delegate_past_until_invalid(sf):
    inbox = SqlAlchemyTaskInbox(sf)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskInvalid):
        await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="owner", to_principal_id="u2", until=datetime.now(timezone.utc), now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_delegate_writes_audit(sf):
    class Audit:
        def __init__(self):
            self.events = []

        async def record(self, evt):
            self.events.append(evt)

    audit = Audit()
    inbox = SqlAlchemyTaskInbox(sf, audit=audit)
    tid = await inbox.create(_spec(), now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="owner", expected_version=1, now=datetime.now(timezone.utc))
    await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="owner", to_principal_id="u2", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))
    assert any(e.kind == "task.delegated" for e in audit.events)
