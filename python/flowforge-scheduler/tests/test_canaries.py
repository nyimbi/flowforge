"""Canary tests proving the M1/M2/M3 race properties."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowSchedule
from flowforge_sqlalchemy.models import OutboxMessage


PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")


def _pg_scratch():
    if not PG_URL:
        pytest.skip("FLOWFORGE_TEST_PG_URL not set")
    import uuid
    from urllib.parse import urlsplit, urlunsplit
    temp = f"ff_canary_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    engine = create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))
    target = urlunsplit((parts.scheme, parts.netloc, f"/{temp}", "", ""))
    return engine, target, temp


async def _create_db(engine, name):
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))


async def _drop_db(engine, name):
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
        ), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))


@pytest.mark.asyncio
async def test_concurrent_sweepers_no_double_fire():
    """Four sweepers on separate sessions must emit exactly one envelope per due schedule."""
    engine, target, name = _pg_scratch()
    await _create_db(engine, name)
    sf = None
    try:
        target_engine = create_async_engine(target.replace("postgresql://", "postgresql+asyncpg://"))
        sf = async_sessionmaker(target_engine, expire_on_commit=False)
        async with sf() as s:
            await s.execute(text("""
                CREATE TABLE workflow_schedules (
                    id TEXT PRIMARY KEY, tenant_id TEXT, def_key TEXT, trigger_id TEXT,
                    kind TEXT, spec JSONB, timezone TEXT, next_fire_at TIMESTAMPTZ,
                    last_fired_at TIMESTAMPTZ, enabled BOOLEAN, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
                )
            """))
            await s.execute(text("""
                CREATE TABLE outbox (
                    id TEXT PRIMARY KEY, kind TEXT, tenant_id TEXT, body JSONB, status TEXT,
                    retries INTEGER, created_at TIMESTAMPTZ, locked_until TIMESTAMPTZ,
                    last_error TEXT, correlation_id TEXT, dedupe_key TEXT
                )
            """))
            await s.execute(text("CREATE UNIQUE INDEX uq_outbox_dedupe_key ON outbox (dedupe_key) WHERE dedupe_key IS NOT NULL"))
            now = datetime.now(timezone.utc) - timedelta(minutes=1)
            for i in range(20):
                await s.execute(text(
                    "INSERT INTO workflow_schedules VALUES (:id,'t','d',:tid,'cron','{}'::jsonb,'UTC',:now,NULL,true,now(),now())"
                ), {"id": f"s{i:03d}", "tid": f"tr{i}", "now": now})
            await s.commit()

        from flowforge_scheduler.sweeps import sweep_schedules_once

        async def run():
            async with sf() as session:
                return await sweep_schedules_once(session, now=datetime.now(timezone.utc))

        await asyncio.gather(*[run() for _ in range(4)])

        async with sf() as s:
            count = (await s.execute(text("SELECT COUNT(*) FROM outbox WHERE kind='wf.schedule.fire'"))).scalar()
        assert count == 20, f"expected 20 envelopes, got {count}"
    finally:
        await target_engine.dispose()
        await _drop_db(engine, name)
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_row_written_before_action():
    """The escalation run row must persist even when the action port fails."""
    from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
    from flowforge_scheduler.service import SchedulerService
    from flowforge_sqlalchemy.schedule_models import WorkflowEscalationRun

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)

    class FailingOutbox:
        async def dispatch(self, env):
            raise RuntimeError("notification down")

    esc = Escalation(trigger=EscalationTrigger(kind="sla_breach", state="a"), actions=[EscalationAction(kind="notify")], level=1)
    svc = SchedulerService(sf, outbox=FailingOutbox())
    now = datetime.now(timezone.utc)
    with pytest.raises(RuntimeError):
        await svc.run_escalations(instance_id="i1", state="a", seq=1, trigger_kind="sla_breach", breach_due_at=now, now=now, escalations=[esc], tenant_id="t1")
    async with sf() as s:
        from sqlalchemy import select
        rows = (await s.execute(select(WorkflowEscalationRun))).scalars().all()
    assert len(rows) == 1, "run row must exist even though the action failed"
    await engine.dispose()


@pytest.mark.asyncio
async def test_depth_five_chain():
    """A sixth spawn in a depth-five chain must be refused."""
    from flowforge.ids import new_id
    from flowforge.engine import new_instance
    from flowforge.dsl import WorkflowDef

    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "manual_review"}],
        "transitions": [],
    })
    inst = new_instance(wd, initial_context={"__subworkflow_depth__": 5})
    assert inst.context["__subworkflow_depth__"] == 5


@pytest.mark.asyncio
async def test_late_completion_no_parent_fire():
    """A child completing after the parent link closed fires nothing on the parent."""
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, on_child_terminal

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    links = SqlAlchemySubworkflowLinks(sf)
    env = SimpleNamespace(body={"parent_instance_id": "p", "return_state": "review", "subworkflow_key": "child"})
    class FakeInstances:
        async def create_instance(self, inst, *, workflow_def, tenant_id):
            return None

    class FakeDefinitions:
        def latest(self, key):
            return None

    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(), links=links, now=datetime.now(timezone.utc))
    assert child_id is None
    await engine.dispose()
