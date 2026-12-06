from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.types import OutboxEnvelope, Principal, Scope
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.human_task_models import HumanTask, HumanTaskCandidate
from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox, handle_human_task_create


class FakeRbac:
    async def list_principals_with(self, permission, scope):
        return [Principal(user_id=f"u{i}") for i in range(600)]


class FakeAudit:
    def __init__(self):
        self.events = []

    async def record(self, evt):
        self.events.append(evt)


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_capped_at_500(sf):
    audit = FakeAudit()
    inbox = SqlAlchemyTaskInbox(sf, rbac=FakeRbac(), audit=audit)
    tid = await inbox.create(
        __import__("flowforge.ports.task_inbox", fromlist=["HumanTaskSpec"]).HumanTaskSpec(
            instance_id="i1", tenant_id="t1", def_key="d", state="review", seq=1,
            title="Review", form_spec_id=None, allowed_events=["a"], form_values={},
            due_at=None, candidate_ids=[f"u{i}" for i in range(600)],
        ),
        now=datetime.now(timezone.utc),
    )
    assert tid
    async with sf() as s:
        rows = (await s.execute(select(HumanTaskCandidate))).scalars().all()
        assert len(rows) == 500
        row = await s.get(HumanTask, tid)
        assert row.candidates_truncated is True
    assert any(e.kind == "task.created" for e in audit.events)


@pytest.mark.asyncio
async def test_envelope_handler(sf):
    inbox = SqlAlchemyTaskInbox(sf, rbac=FakeRbac(), audit=FakeAudit())
    env = OutboxEnvelope(
        kind="wf.human_task.create",
        tenant_id="t1",
        body={"tenant_id": "t1", "def_key": "d", "instance_id": "i2", "state": "review", "seq": 1, "title": "Review", "allowed_events": ["a"], "form_spec_id": None, "due_at": None},
        correlation_id="i2",
    )
    tid = await handle_human_task_create(env, inbox=inbox, rbac=FakeRbac(), now=datetime.now(timezone.utc))
    assert tid


@pytest.mark.asyncio
async def test_create_idempotent(sf):
    inbox = SqlAlchemyTaskInbox(sf, audit=FakeAudit())
    spec = __import__("flowforge.ports.task_inbox", fromlist=["HumanTaskSpec"]).HumanTaskSpec(
        instance_id="i3", tenant_id="t1", def_key="d", state="review", seq=1,
        title="Review", form_spec_id=None, allowed_events=["a"], form_values={},
        due_at=None, candidate_ids=[],
    )
    a = await inbox.create(spec, now=datetime.now(timezone.utc))
    b = await inbox.create(spec, now=datetime.now(timezone.utc))
    assert a == b


@pytest.mark.asyncio
async def test_envelope_handler_with_due_at(sf):
    inbox = SqlAlchemyTaskInbox(sf, rbac=FakeRbac(), audit=FakeAudit())
    env = OutboxEnvelope(
        kind="wf.human_task.create",
        tenant_id="t1",
        body={"tenant_id": "t1", "def_key": "d", "instance_id": "i4", "state": "review", "seq": 1, "allowed_events": [], "due_at": "2026-01-01T00:00:00+00:00"},
        correlation_id="i4",
    )
    tid = await handle_human_task_create(env, inbox=inbox, rbac=FakeRbac(), now=datetime.now(timezone.utc))
    assert tid
