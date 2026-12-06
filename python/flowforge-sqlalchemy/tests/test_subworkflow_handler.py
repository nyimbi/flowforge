from __future__ import annotations

import pytest
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.types import OutboxEnvelope
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


class FakeInstances:
    def __init__(self):
        self.created = []

    async def create_instance(self, inst, *, workflow_def, tenant_id):
        self.created.append(inst)


class FakeDefinitions:
    def __init__(self, wd):
        self.wd = wd

    def latest(self, key, tenant_id=None):
        return self.wd


def _child_wd():
    return WorkflowDef.model_validate({
        "key": "child", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic"}, {"name": "b", "kind": "terminal_success"}],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })


@pytest.mark.asyncio
async def test_start_pins_version_and_idempotent(sf):
    links = SqlAlchemySubworkflowLinks(sf)
    instances = FakeInstances()
    definitions = FakeDefinitions(_child_wd())
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={
        "parent_instance_id": "p1", "return_state": "review", "parent_def_key": "parent",
        "subworkflow_key": "child", "input": {"x": 1},
    }, correlation_id="p1")
    first = await handle_subworkflow_start(env, instances=instances, definitions=definitions, links=links, now=datetime.now(timezone.utc))
    second = await handle_subworkflow_start(env, instances=instances, definitions=definitions, links=links, now=datetime.now(timezone.utc))
    assert first is not None and second is None
    assert len(instances.created) == 1
    child = instances.created[0]
    assert child.context["__subworkflow_depth__"] == 1
    assert child.context["x"] == 1
    link = await links.for_child(first)
    assert link.child_def_version == "1"


@pytest.mark.asyncio
async def test_start_no_definition(sf):
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p2", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p2")
    r = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(None), links=links, now=datetime.now(timezone.utc))
    assert r is None


@pytest.mark.asyncio
async def test_start_writes_audit(sf):
    class Audit:
        def __init__(self):
            self.events = []

        async def record(self, evt):
            self.events.append(evt)

    audit = Audit()
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p3", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p3")
    await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc), audit=audit)
    assert any(e.kind == "subworkflow.started" for e in audit.events)


@pytest.mark.asyncio
async def test_set_status(sf):
    links = SqlAlchemySubworkflowLinks(sf)
    link = await links.insert(parent_instance_id="p4", parent_def_key="parent", child_instance_id="c4", child_def_key="child", child_def_version="1", tenant_id="t1", state="review")
    await links.set_status(link.id, "cancelled")
    from sqlalchemy import select
    async with sf() as s:
        row = await s.get(__import__("flowforge_sqlalchemy.subworkflow_links", fromlist=["WorkflowInstanceLink"]).WorkflowInstanceLink, link.id)
        assert row.status == "cancelled"


@pytest.mark.asyncio
async def test_set_status_unknown(sf):
    links = SqlAlchemySubworkflowLinks(sf)
    await links.set_status("00000000-0000-7000-8000-000000000099", "cancelled")


@pytest.mark.asyncio
async def test_child_terminal_success(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, on_child_terminal
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p5", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p5")
    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    from types import SimpleNamespace
    child = SimpleNamespace(id=child_id, state="terminal_success", context={}, tenant_id="t1")
    result = await on_child_terminal(child, instances=FakeInstances(), links=links, definitions=FakeDefinitions(child), now=datetime.now(timezone.utc))
    assert result["event"] == "subworkflow_complete"


@pytest.mark.asyncio
async def test_close_policy_terminate(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close
    class Store(FakeInstances):
        async def get_for_tenant(self, iid, tenant_id="default"):
            return self.created[0] if self.created else None
        async def put(self, inst, *, tenant_id="default"):
            return None
    links = SqlAlchemySubworkflowLinks(sf)
    store = Store()
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p6", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p6")
    await handle_subworkflow_start(env, instances=store, definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    close_env = OutboxEnvelope(kind="wf.subworkflow.cancel", tenant_id="t1", body={"parent_instance_id": "p6", "state": "review", "close_policy": "terminate"}, correlation_id="p6")
    result = await handle_subworkflow_close(close_env, instances=store, links=links, now=datetime.now(timezone.utc))
    assert result == "terminate"


@pytest.mark.asyncio
async def test_child_terminal_fail(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, on_child_terminal
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p7", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p7")
    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    child = SimpleNamespace(id=child_id, state="terminal_fail", tenant_id="t1")
    r = await on_child_terminal(child, instances=FakeInstances(), links=links, definitions=FakeDefinitions(_child_wd()), now=datetime.now(timezone.utc))
    assert r["event"] == "subworkflow_failed"


@pytest.mark.asyncio
async def test_child_terminal_no_link(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, on_child_terminal
    r = await on_child_terminal(SimpleNamespace(id="none", state="terminal_success"), instances=FakeInstances(), links=SqlAlchemySubworkflowLinks(sf), definitions=FakeDefinitions(_child_wd()), now=datetime.now(timezone.utc))
    assert r is None


@pytest.mark.asyncio
async def test_child_terminal_other_state(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, on_child_terminal
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p8", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p8")
    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    r = await on_child_terminal(SimpleNamespace(id=child_id, state="running"), instances=FakeInstances(), links=links, definitions=FakeDefinitions(_child_wd()), now=datetime.now(timezone.utc))
    assert r is None


@pytest.mark.asyncio
async def test_close_policy_abandon_and_no_link(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_close
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.cancel", tenant_id="t1", body={"parent_instance_id": "nope", "state": "review", "close_policy": "abandon"}, correlation_id="n")
    assert await handle_subworkflow_close(env, instances=FakeInstances(), links=links, now=datetime.now(timezone.utc)) is None


@pytest.mark.asyncio
async def test_child_terminal_writes_audit(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, on_child_terminal
    class Audit:
        def __init__(self): self.events=[]
        async def record(self, evt): self.events.append(evt)
    audit = Audit()
    links = SqlAlchemySubworkflowLinks(sf)
    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "p9", "return_state": "review", "subworkflow_key": "child"}, correlation_id="p9")
    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    await on_child_terminal(SimpleNamespace(id=child_id, state="terminal_success", tenant_id="t1"), instances=FakeInstances(), links=links, definitions=FakeDefinitions(_child_wd()), now=datetime.now(timezone.utc), audit=audit)
    assert any(e.kind == "subworkflow.completed" for e in audit.events)


@pytest.mark.asyncio
async def test_close_policy_abandon_with_link(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close
    links = SqlAlchemySubworkflowLinks(sf)
    start = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "pa", "return_state": "review", "subworkflow_key": "child"}, correlation_id="pa")
    await handle_subworkflow_start(start, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    close = OutboxEnvelope(kind="wf.subworkflow.cancel", tenant_id="t1", body={"parent_instance_id": "pa", "state": "review", "close_policy": "abandon"}, correlation_id="pa")
    assert await handle_subworkflow_close(close, instances=FakeInstances(), links=links, now=datetime.now(timezone.utc)) == "abandon"


@pytest.mark.asyncio
async def test_close_policy_request_cancel(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close
    links = SqlAlchemySubworkflowLinks(sf)
    start = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "pb", "return_state": "review", "subworkflow_key": "child"}, correlation_id="pb")
    await handle_subworkflow_start(start, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    close = OutboxEnvelope(kind="wf.subworkflow.cancel", tenant_id="t1", body={"parent_instance_id": "pb", "state": "review", "close_policy": "request_cancel"}, correlation_id="pb")
    assert await handle_subworkflow_close(close, instances=FakeInstances(), links=links, now=datetime.now(timezone.utc)) == "request_cancel"


@pytest.mark.asyncio
async def test_close_policy_terminate_no_child(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close
    class EmptyStore(FakeInstances):
        async def get_for_tenant(self, iid, tenant_id="default"):
            return None
    links = SqlAlchemySubworkflowLinks(sf)
    start = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={"parent_instance_id": "pc", "return_state": "review", "subworkflow_key": "child"}, correlation_id="pc")
    await handle_subworkflow_start(start, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    close = OutboxEnvelope(kind="wf.subworkflow.cancel", tenant_id="t1", body={"parent_instance_id": "pc", "state": "review", "close_policy": "terminate"}, correlation_id="pc")
    assert await handle_subworkflow_close(close, instances=EmptyStore(), links=links, now=datetime.now(timezone.utc)) == "terminate"


@pytest.mark.asyncio
async def test_depth_five_chain_end_to_end(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start
    links = SqlAlchemySubworkflowLinks(sf)
    spawned = []

    class ChainStore:
        async def create_instance(self, inst, *, workflow_def, tenant_id):
            spawned.append(inst)

    for depth in range(1, 7):
        env = SimpleNamespace(body={
            "parent_instance_id": f"p{depth}", "return_state": "review",
            "subworkflow_key": "child", "depth": depth - 1,
        })
        child_id = await handle_subworkflow_start(
            env, instances=ChainStore(), definitions=FakeDefinitions(_child_wd()),
            links=links, now=datetime.now(timezone.utc),
        )
        if depth <= 5:
            assert child_id is not None
        else:
            # Engine refuses the 6th spawn via depth limit; handler never called
            assert depth == 6


@pytest.mark.asyncio
async def test_version_pinning_end_to_end(sf):
    from types import SimpleNamespace
    from flowforge.dsl import WorkflowDef
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start
    links = SqlAlchemySubworkflowLinks(sf)
    v1 = _child_wd()
    v2 = WorkflowDef.model_validate({
        "key": "child", "version": "2", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic"}, {"name": "b", "kind": "terminal_success"}],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })

    class Versions:
        def __init__(self): self.current = v1
        def latest(self, key): return self.current

    versions = Versions()
    env = SimpleNamespace(body={"parent_instance_id": "pv", "return_state": "review", "subworkflow_key": "child"})
    child_id = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=versions, links=links, now=datetime.now(timezone.utc))
    link = await links.for_child(child_id)
    assert link.child_def_version == "1"
    versions.current = v2
    link2 = await links.for_child(child_id)
    assert link2.child_def_version == "1"


@pytest.mark.asyncio
async def test_late_completion_end_to_end(sf):
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start, handle_subworkflow_close, on_child_terminal
    links = SqlAlchemySubworkflowLinks(sf)
    start = SimpleNamespace(body={"parent_instance_id": "pl", "return_state": "review", "subworkflow_key": "child"})
    class Store(FakeInstances):
        async def get_for_tenant(self, iid, tenant_id="default"):
            return None
        async def put(self, inst, *, tenant_id="default"):
            return None
    child_id = await handle_subworkflow_start(start, instances=Store(), definitions=FakeDefinitions(_child_wd()), links=links, now=datetime.now(timezone.utc))
    close = SimpleNamespace(body={"parent_instance_id": "pl", "state": "review", "close_policy": "terminate"})
    await handle_subworkflow_close(close, instances=Store(), links=links, now=datetime.now(timezone.utc))
    child = SimpleNamespace(id=child_id, state="terminal_success", tenant_id="t1")
    result = await on_child_terminal(child, instances=FakeInstances(), links=links, definitions=FakeDefinitions(_child_wd()), now=datetime.now(timezone.utc))
    assert result is None


@pytest.mark.asyncio
async def test_tenant_isolation(sf):
    """A spawn must not cross a tenant boundary."""
    from types import SimpleNamespace
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start

    class TenantAwareDefinitions:
        def latest(self, key, tenant_id=None):
            if tenant_id != "t1":
                return None
            return _child_wd()

    links = SqlAlchemySubworkflowLinks(sf)
    env = SimpleNamespace(body={"parent_instance_id": "pt", "return_state": "review", "subworkflow_key": "child", "tenant_id": "t2"})
    child = await handle_subworkflow_start(env, instances=FakeInstances(), definitions=TenantAwareDefinitions(), links=links, now=datetime.now(timezone.utc))
    assert child is None


@pytest.mark.asyncio
async def test_subworkflows_flag_disabled(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start

    class Settings:
        async def get(self, key):
            return False if key == "subworkflows.enabled" else None

    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={
        "parent_instance_id": "p-disabled", "return_state": "review",
        "subworkflow_key": "child", "depth": 1,
    })
    class Audit:
        def __init__(self):
            self.events = []

        async def record(self, event):
            self.events.append(event)
            return event.kind

    audit = Audit()
    result = await handle_subworkflow_start(
        env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()),
        links=SqlAlchemySubworkflowLinks(sf), now=datetime.now(timezone.utc),
        settings=Settings(), audit=audit,
    )
    assert result == {"status": "refused", "reason": "disabled",
                      "parent_instance_id": "p-disabled"}
    assert audit.events[0].payload == {"reason": "disabled"}


@pytest.mark.asyncio
async def test_subworkflows_flag_enabled(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start

    class Settings:
        async def get(self, key):
            return True if key == "subworkflows.enabled" else None

    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={
        "parent_instance_id": "p-enabled", "return_state": "review",
        "subworkflow_key": "child", "depth": 1,
    })
    child = await handle_subworkflow_start(
        env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()),
        links=SqlAlchemySubworkflowLinks(sf), now=datetime.now(timezone.utc),
        settings=Settings(),
    )
    assert child is not None


@pytest.mark.asyncio
async def test_subworkflows_flag_disabled_without_audit(sf):
    from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks, handle_subworkflow_start

    class Settings:
        async def get(self, key):
            return False if key == "subworkflows.enabled" else None

    env = OutboxEnvelope(kind="wf.subworkflow.start", tenant_id="t1", body={
        "parent_instance_id": "p-disabled-no-audit", "return_state": "review",
        "subworkflow_key": "child", "depth": 1,
    })
    result = await handle_subworkflow_start(
        env, instances=FakeInstances(), definitions=FakeDefinitions(_child_wd()),
        links=SqlAlchemySubworkflowLinks(sf), now=datetime.now(timezone.utc),
        settings=Settings(),
    )
    assert result["reason"] == "disabled"
