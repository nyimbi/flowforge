"""U1-8: escalation execution, run ledger, and action dispatch."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge.engine.escalation import EscalationRunRecord, plan_escalations
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowEscalationRun


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


class FakeOutbox:
    def __init__(self, handler=None):
        self.sent = []
        self.handler = handler

    async def dispatch(self, envelope):
        self.sent.append(envelope)
        if self.handler is not None:
            await self.handler(envelope)


class FakeNotification:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.calls = []

    async def send(self, channel, recipient, rendered):
        self.calls.append((channel, recipient, rendered))
        if self.fail:
            raise RuntimeError("notification provider down")


class FakeRbac:
    async def list_principals_with(self, *, permission, scope):
        return ["u1", "u2"]


class FakeTasks:
    def __init__(self):
        self.tasks = []

    async def create_task(self, *, kind, ref, note):
        self.tasks.append((kind, ref, note))
        return "task-1"


def _escalations():
    return [
        Escalation(
            trigger=EscalationTrigger(kind="sla_breach", state="a"),
            actions=[EscalationAction(kind="notify", template="level one")],
            level=1, after_seconds=0, repeat=False,
        ),
        Escalation(
            trigger=EscalationTrigger(kind="sla_breach", state="a"),
            actions=[EscalationAction(kind="notify", template="level two")],
            level=2, after_seconds=3600, repeat=False,
        ),
    ]


@pytest.mark.asyncio
async def test_level_one_runs_then_level_two_at_its_time(sf):
    from flowforge_scheduler.service import SchedulerService

    outbox = FakeOutbox()
    service = SchedulerService(sf, outbox)
    due = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)

    first = await service.run_escalations(
        instance_id="i1", state="a", seq=1, trigger_kind="sla_breach",
        breach_due_at=due, now=due + timedelta(seconds=0),
        escalations=_escalations(), tenant_id="t1",
    )
    second = await service.run_escalations(
        instance_id="i1", state="a", seq=1, trigger_kind="sla_breach",
        breach_due_at=due, now=due + timedelta(seconds=3600),
        escalations=_escalations(), tenant_id="t1",
    )
    third = await service.run_escalations(
        instance_id="i1", state="a", seq=1, trigger_kind="sla_breach",
        breach_due_at=due, now=due + timedelta(seconds=3600),
        escalations=_escalations(), tenant_id="t1",
    )
    assert (first, second, third) == (1, 1, 0)
    async with sf() as session:
        rows = (await session.execute(
            select(WorkflowEscalationRun).order_by(WorkflowEscalationRun.escalation_id)
        )).scalars().all()
    assert [r.escalation_id for r in rows] == ["esc-1", "esc-2"]
    assert len(outbox.sent) == 2


@pytest.mark.asyncio
async def test_run_row_written_before_action(sf):
    """Canary: a failing notification leaves the committed run ledger row."""
    from flowforge_scheduler.handlers import EscalationActionHandler
    from flowforge_scheduler.service import SchedulerService

    handler = EscalationActionHandler(notification=FakeNotification(fail=True))
    outbox = FakeOutbox(handler=handler)
    service = SchedulerService(sf, outbox)
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    count = await service.run_escalations(
        instance_id="i2", state="a", seq=1, trigger_kind="sla_breach",
        breach_due_at=now, now=now,
        escalations=[_escalations()[0]], tenant_id="t1",
    )
    assert count == 1
    async with sf() as session:
        rows = (await session.execute(select(WorkflowEscalationRun))).scalars().all()
    assert len(rows) == 1
    assert handler.results[0]["status"] == "failed"
    assert "notification provider down" in handler.results[0]["reason"]
    assert handler.results[0]["dedupe_key"].startswith("esc:i2:1:esc-1:1:")


@pytest.mark.asyncio
async def test_manual_endpoint_continues_run_no(sf):
    from fastapi import FastAPI
    from flowforge.ports.types import Principal
    from flowforge.dsl import WorkflowDef
    from flowforge_fastapi import (
        StaticPrincipalExtractor, StaticTenantResolver, mount_routers, reset_state,
    )
    from flowforge_fastapi.registry import get_registry
    from flowforge_scheduler.service import SchedulerService

    wd = WorkflowDef.model_validate({
        "key": "d", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic"}],
        "transitions": [],
        "escalations": _escalations(),
    })
    reset_state()
    get_registry().register(wd)
    service = SchedulerService(sf, FakeOutbox())
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    for _ in range(2):
        await service.run_escalations(
            instance_id="i3", state="a", seq=1, trigger_kind="sla_breach",
            breach_due_at=now, now=now + timedelta(seconds=3600),
            escalations=[_escalations()[1]], tenant_id="t1",
        )
    # The level-2 escalation has repeat=False, so seed two runs directly to
    # emulate two automatic triggers of a repeatable level.
    async with sf() as session:
        for run_no in (1, 2):
            session.add(WorkflowEscalationRun(
                id=f"run-{run_no}", tenant_id="t1", instance_id="i3",
                state="a", seq=1, escalation_id="esc-2", run_no=run_no,
                fired_at=now + timedelta(seconds=7200 + run_no),
            ))
        await session.execute(text(
            "INSERT INTO workflow_instances "
            "(id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at) "
            "VALUES ('i3','t1','d','1','s','a',false,'{}',:now,:now) "
            "ON CONFLICT (id) DO UPDATE SET state = 'a'"
        ), {"now": now})
        await session.commit()

    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
        registry=get_registry(),
    )
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/instances/i3/escalations/esc-2", json={},
            headers={"Idempotency-Key": "manual-esc"},
        )
    assert response.status_code == 200, response.text
    async with sf() as session:
        rows = (await session.execute(
            select(WorkflowEscalationRun).where(
                WorkflowEscalationRun.escalation_id == "esc-2"
            )
        )).scalars().all()
    assert max(r.run_no for r in rows) == 3


@pytest.mark.asyncio
async def test_action_dispatch_branches():
    """notify/reassign/fire_event/create_ops_task all report explicit results."""
    from flowforge_scheduler.handlers import EscalationActionHandler

    handler = EscalationActionHandler(
        notification=FakeNotification(), rbac=FakeRbac(), tasks=FakeTasks(),
    )
    for kind, template in (
        ("notify", "hi"), ("reassign", ""), ("create_ops_task", "look"),
        ("unknown", ""),
    ):
        result = await handler({"kind": kind, "template": template, "instance_id": "i1"})
        assert result["kind"] == kind
    assert handler.results[0]["status"] == "ok"
    assert handler.results[1]["status"] == "failed"  # reassign needs M2
    assert handler.results[3]["status"] == "failed"
    assert handler.tasks.tasks == [("escalation", "i1", "look")]

    bare = EscalationActionHandler()
    for kind in ("notify", "fire_event", "create_ops_task"):
        result = await bare({"kind": kind, "template": "x", "instance_id": "i1"})
        assert result["status"] == "failed"


def test_planner_manual_continues_run_no():
    esc = _escalations()[1]
    runs = [EscalationRunRecord("esc-2", 2, datetime(2026, 6, 1, tzinfo=timezone.utc))]
    planned = plan_escalations(
        [esc], trigger_kind="manual",
        breach_due_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
        now=datetime(2026, 6, 1, tzinfo=timezone.utc), runs=runs,
    )
    assert len(planned) == 1 and planned[0].run_no == 3


@pytest.mark.asyncio
async def test_fire_event_action_path():
    from flowforge_scheduler.handlers import EscalationActionHandler

    class Store:
        async def get_for_tenant(self, iid, tenant_id="default"):
            return {"id": iid, "state": "a"}

    fired = []

    async def fire_fn(wd, inst, event, *, tenant_id):
        fired.append((inst["id"], event, tenant_id))

    handler = EscalationActionHandler(
        fire_fn=fire_fn, instance_store=Store(), notification=FakeNotification(),
    )
    result = await handler({
        "kind": "fire_event", "template": "cancel",
        "instance_id": "i4", "tenant_id": "t1",
    })
    assert result["status"] == "ok"
    assert fired == [("i4", "cancel", "t1")]

    class MissingStore:
        async def get_for_tenant(self, iid, tenant_id="default"):
            return None

    missing = EscalationActionHandler(
        fire_fn=fire_fn, instance_store=MissingStore(),
    )
    assert (await missing({
        "kind": "fire_event", "template": "cancel", "instance_id": "gone",
    }))["status"] == "failed"
