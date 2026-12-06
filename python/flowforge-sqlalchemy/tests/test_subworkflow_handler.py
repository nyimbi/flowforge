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

    def latest(self, key):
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
