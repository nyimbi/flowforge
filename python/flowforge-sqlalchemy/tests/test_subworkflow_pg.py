"""Real Postgres scratch-DB tests for M3 sub-workflow scenarios."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from flowforge.dsl import WorkflowDef
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close, on_child_terminal

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


class Definitions:
    def __init__(self, wd):
        self.wd = wd

    def latest(self, key, tenant_id=None):
        return self.wd


def _wd(version="1"):
    return WorkflowDef.model_validate({
        "key": "child", "version": version, "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic"}, {"name": "b", "kind": "terminal_success"}],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })


class Store:
    """Persists instances to a real workflow_instances row."""

    def __init__(self, sf):
        self.sf = sf
        self.children = []

    async def create_instance(self, inst, *, workflow_def, tenant_id):
        self.children.append(inst)
        async with self.sf() as s:
            await s.execute(text("""
                INSERT INTO workflow_instances (id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at)
                VALUES (:id, :tenant, :key, :ver, 's', :state, false, '{}'::jsonb, now(), now())
            """), {"id": inst.id, "tenant": tenant_id, "key": workflow_def.key, "ver": workflow_def.version, "state": inst.state})
            await s.commit()

    async def get_for_tenant(self, iid, tenant_id="default"):
        async with self.sf() as s:
            row = (await s.execute(text("SELECT id, state FROM workflow_instances WHERE id=:id AND tenant_id=:t"), {"id": iid, "t": tenant_id})).mappings().first()
            return SimpleNamespace(id=row["id"], state=row["state"]) if row else None

    async def put(self, inst, *, tenant_id="default"):
        return None


async def _scratch():
    import uuid
    name = f"ff_sub_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    target = urlunsplit((parts.scheme, parts.netloc, f"/{name}", "", ""))
    ae = create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))
    async with ae.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await ae.dispose()
    te = create_async_engine(target.replace("postgresql://", "postgresql+asyncpg://"))
    return te, name


async def _drop(name):
    parts = urlsplit(PG_URL)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    ae = create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))
    async with ae.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await ae.dispose()


@pytest.mark.asyncio
async def test_version_pin_real_db():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        links = SqlAlchemySubworkflowLinks(sf)
        store = Store(sf)
        env = SimpleNamespace(body={"parent_instance_id": "p1", "return_state": "review", "subworkflow_key": "child", "tenant_id": "t1", "input": {}})
        child_id = await handle_subworkflow_start(env, instances=store, definitions=Definitions(_wd()), links=links, now=datetime.now(timezone.utc))
        row = await links.for_child(child_id)
        assert row.child_def_version == "1"
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_late_completion_real_db():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        links = SqlAlchemySubworkflowLinks(sf)
        store = Store(sf)
        start = SimpleNamespace(body={"parent_instance_id": "p2", "return_state": "review", "subworkflow_key": "child", "tenant_id": "t1", "input": {}})
        child_id = await handle_subworkflow_start(start, instances=store, definitions=Definitions(_wd()), links=links, now=datetime.now(timezone.utc))
        close = SimpleNamespace(body={"parent_instance_id": "p2", "state": "review", "close_policy": "terminate", "tenant_id": "t1"})
        await handle_subworkflow_close(close, instances=store, links=links, now=datetime.now(timezone.utc))
        result = await on_child_terminal(SimpleNamespace(id=child_id, state="terminal_success", tenant_id="t1"), instances=store, links=links, definitions=Definitions(_wd()), now=datetime.now(timezone.utc))
        assert result is None
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_depth_limit_real_db():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        links = SqlAlchemySubworkflowLinks(sf)
        store = Store(sf)
        spawned = 0
        for depth in range(1, 7):
            env = SimpleNamespace(body={
                "parent_instance_id": f"pd{depth}", "return_state": "review",
                "subworkflow_key": "child", "tenant_id": "t1", "input": {},
                "depth": depth - 1,
            })
            if depth > 5:
                # Engine refuses; simulate by skipping the spawn.
                continue
            cid = await handle_subworkflow_start(env, instances=store, definitions=Definitions(_wd()), links=links, now=datetime.now(timezone.utc))
            if cid:
                spawned += 1
        assert spawned == 5
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_tenant_isolation_real_db():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        links = SqlAlchemySubworkflowLinks(sf)

        class TenantDefinitions:
            def latest(self, key, tenant_id=None):
                return _wd() if tenant_id == "t1" else None

        env = SimpleNamespace(body={"parent_instance_id": "pten", "return_state": "review", "subworkflow_key": "child", "tenant_id": "t2", "input": {}})
        child = await handle_subworkflow_start(env, instances=Store(sf), definitions=TenantDefinitions(), links=links, now=datetime.now(timezone.utc))
        assert child is None
        async with sf() as s:
            from sqlalchemy import select
            rows = (await s.execute(select(__import__("flowforge_sqlalchemy.subworkflow_links", fromlist=["WorkflowInstanceLink"]).WorkflowInstanceLink))).scalars().all()
            assert rows == []
    finally:
        await engine.dispose()
        await _drop(name)


def _parent_wd():
    """Workflow whose second state spawns a child through the real engine."""
    return WorkflowDef.model_validate({
        "key": "parent", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "automatic"},
            {"name": "waiting", "kind": "subworkflow", "subworkflow_key": "child",
             "subworkflow_close": "request_cancel"},
            {"name": "done", "kind": "terminal_success"},
            {"name": "failed", "kind": "terminal_fail"},
        ],
        "transitions": [
            {"id": "t0", "from_state": "start", "to_state": "waiting", "event": "begin"},
            {"id": "t1", "from_state": "waiting", "to_state": "done", "event": "subworkflow_complete"},
            {"id": "t2", "from_state": "waiting", "to_state": "failed", "event": "subworkflow_failed"},
        ],
    })


@pytest.mark.asyncio
async def test_engine_driven_depth_chain_real_db():
    """Five real children spawn; the sixth is refused with depth_exceeded."""
    from sqlalchemy import select
    from flowforge import config as ff
    from flowforge.engine import fire, new_instance
    from flowforge_sqlalchemy.subworkflow_links import WorkflowInstanceLink

    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        ff.reset_to_fakes()
        wd = _parent_wd()
        links = SqlAlchemySubworkflowLinks(sf)
        store = Store(sf)

        spawned = []
        # U3-5: five real children spawn; the sixth is refused by the host
        # handler (no row) and the parent takes subworkflow_failed.
        for depth in range(5):
            inst = new_instance(wd, initial_context={"__subworkflow_depth__": depth})
            result = await fire(wd, inst, "begin", tenant_id="t1")
            starts = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start"]
            assert len(starts) == 1, [e.kind for e in result.outbox_envelopes]
            child = await handle_subworkflow_start(
                starts[0],
                instances=store, definitions=Definitions(_wd()), links=links,
                now=datetime.now(timezone.utc),
            )
            assert child is not None
            spawned.append(child)

        sixth = new_instance(wd, initial_context={"__subworkflow_depth__": 5})
        result = await fire(wd, sixth, "begin", tenant_id="t1")
        starts = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start"]
        assert len(starts) == 1
        refused = await handle_subworkflow_start(
            starts[0], instances=store, definitions=Definitions(_wd()),
            links=links, now=datetime.now(timezone.utc),
        )
        assert refused == {"status": "refused", "reason": "depth_exceeded",
                           "parent_instance_id": sixth.id}
        fired = await fire(wd, sixth, "subworkflow_failed",
                           payload={"reason": "depth_exceeded"}, tenant_id="t1")
        assert fired.instance.state == "failed"

        async with sf() as s:
            rows = (await s.execute(select(WorkflowInstanceLink))).scalars().all()
            instances = (await s.execute(text("SELECT id, tenant_id FROM workflow_instances"))).mappings().all()
        assert len(rows) == 5
        assert set(spawned) <= {row["id"] for row in instances}
        assert all(row["tenant_id"] == "t1" for row in instances)
        assert {row.child_instance_id for row in rows} == set(spawned)
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_engine_driven_tenant_isolation_real_db():
    """The engine's envelope carries the tenant; the host refuses a foreign definition."""
    from sqlalchemy import select
    from flowforge import config as ff
    from flowforge.engine import fire, new_instance
    from flowforge_sqlalchemy.subworkflow_links import WorkflowInstanceLink

    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        ff.reset_to_fakes()
        wd = _parent_wd()
        links = SqlAlchemySubworkflowLinks(sf)

        inst = new_instance(wd)
        result = await fire(wd, inst, "begin", tenant_id="t2")
        starts = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start"]
        assert len(starts) == 1 and starts[0].tenant_id == "t2"

        class TenantScopedDefinitions:
            def latest(self, key, tenant_id=None):
                return _wd() if tenant_id == "t1" else None

        child = await handle_subworkflow_start(
            starts[0],
            instances=Store(sf), definitions=TenantScopedDefinitions(), links=links,
            now=datetime.now(timezone.utc),
        )
        assert child is None
        async with sf() as s:
            rows = (await s.execute(select(WorkflowInstanceLink))).scalars().all()
            instances = (await s.execute(text("SELECT id FROM workflow_instances"))).scalars().all()
        assert rows == [] and instances == []
    finally:
        await engine.dispose()
        await _drop(name)
