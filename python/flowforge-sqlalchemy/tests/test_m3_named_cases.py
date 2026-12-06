"""M3 named cases from the sota-parity spec."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.subworkflow_mapping import apply_input
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.subworkflow_links import SqlAlchemySubworkflowLinks


@pytest.mark.asyncio
async def test_depth_bound_enforced():
    from flowforge import config as ff

    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "p", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "automatic"},
            {"name": "waiting", "kind": "subworkflow", "subworkflow_key": "child",
             "subworkflow_input": {"amount": "context.amount"}},
        ],
        "transitions": [{
            "id": "t0", "from_state": "start", "to_state": "waiting", "event": "go",
        }],
    })
    inst = new_instance(wd, initial_context={"__subworkflow_depth__": 5, "amount": 1})
    result = await fire(wd, inst, "go", tenant_id="t1")
    failures = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.fail_local"]
    assert len(failures) == 1
    assert failures[0].body["reason"] == "depth_exceeded"


def test_parent_context_wrapped():
    out = apply_input({"claim": {"amount": 500}}, {"amount": "context.claim.amount"})
    assert out == {"amount": 500}


@pytest_asyncio.fixture
async def sf(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'links.db'}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


class _Instances:
    async def get_for_tenant(self, iid, tenant_id="default"):
        return None

    async def put(self, inst, *, tenant_id="default"):
        return None


@pytest.mark.asyncio
async def test_parent_closed(sf):
    links = SqlAlchemySubworkflowLinks(sf)
    link = await links.insert(
        parent_instance_id="p1", parent_def_key="p", child_instance_id="c1",
        child_def_key="c", child_def_version="1", tenant_id="t1", state="waiting",
    )
    from flowforge_sqlalchemy.subworkflow_links import handle_subworkflow_close
    from types import SimpleNamespace

    policy = await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": "p1", "state": "waiting",
                              "close_policy": "terminate", "tenant_id": "t1"}),
        instances=_Instances(), links=links, now=datetime.now(timezone.utc),
    )
    assert policy == "terminate"
    updated = await links.for_child("c1")
    assert updated.status == "cancelled" and updated.id == link.id


@pytest.mark.asyncio
async def test_depth_one_lists_direct_children_only(sf):
    from flowforge_fastapi.tree_router import _tree_rows

    async with sf() as session:
        for parent, child in (("r", "c1"), ("c1", "c2")):
            await session.execute(
                __import__("sqlalchemy").text(
                    "INSERT INTO workflow_instance_links "
                    "(id, parent_instance_id, tenant_id, child_instance_id, state, "
                    "parent_def_key, child_def_key, child_def_version, status, created_at) "
                    "VALUES (:id, :parent, 't1', :child, 'waiting', 'p', 'c', '1', "
                    "'running', CURRENT_TIMESTAMP)"
                ),
                {"id": f"l-{child}", "parent": parent, "child": child},
            )
        await session.commit()
        rows = await _tree_rows(session, "r", "t1", 1)
    assert [row["id"] for row in rows] == ["c1"]
