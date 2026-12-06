"""U3-5: sub-workflow links against a real Postgres scratch database.

Every child and parent is a real definition loaded from ``fixtures/subworkflow``,
every child is a real row in ``workflow_instances``, and every link is a real
row in ``workflow_instance_links``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.subworkflow_mapping import apply_output_mapping
from flowforge.ports.types import AuditEvent
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.models import WorkflowInstance
from flowforge_sqlalchemy.subworkflow_links import (
    WorkflowInstanceLink,
    SqlAlchemySubworkflowLinks,
    handle_subworkflow_close,
    handle_subworkflow_start,
    on_child_terminal,
)

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")

FIXTURES = Path(__file__).parent / "fixtures" / "subworkflow"
TENANT = "t1"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _load(name: str) -> WorkflowDef:
    return WorkflowDef.model_validate(json.loads((FIXTURES / name).read_text()))


class Definitions:
    """Versioned definition source; ``current`` controls ``latest``."""

    def __init__(self, versions: dict[str, WorkflowDef], current: str = "1") -> None:
        self.versions = versions
        self.current = current

    def latest(self, key: str, tenant_id: str | None = None) -> WorkflowDef | None:
        return self.versions.get(self.current)

    def by_version(self, key: str, version: str) -> WorkflowDef | None:
        return self.versions.get(version)


class AuditRecorder:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def record(self, event: AuditEvent) -> AuditEvent:
        self.events.append(event)
        return event

    @property
    def kinds(self) -> list[str]:
        return [event.kind for event in self.events]


@dataclass
class StoredInstance:
    id: str
    state: str
    context: dict[str, Any]
    tenant_id: str
    def_key: str
    def_version: str

    @property
    def terminal(self) -> bool:
        return self.state.startswith("terminal_")


class InstanceStore:
    """Persists real instances and exposes the port surface handlers need."""

    def __init__(self, session_factory) -> None:
        self.sf = session_factory

    async def create_instance(self, inst, *, workflow_def, tenant_id=TENANT) -> None:
        async with self.sf() as session:
            session.add(WorkflowInstance(
                id=inst.id, tenant_id=tenant_id, def_key=workflow_def.key,
                def_version=workflow_def.version,
                subject_kind=workflow_def.subject_kind, state=inst.state,
                terminal=False, context=dict(inst.context),
                created_at=NOW, updated_at=NOW,
            ))
            await session.commit()

    async def get_for_tenant(self, instance_id: str, tenant_id: str = TENANT):
        async with self.sf() as session:
            row = (await session.execute(select(WorkflowInstance).where(
                WorkflowInstance.id == instance_id,
                WorkflowInstance.tenant_id == tenant_id,
            ))).scalar_one_or_none()
            return StoredInstance(
                id=row.id, state=row.state, context=dict(row.context),
                tenant_id=row.tenant_id, def_key=row.def_key,
                def_version=row.def_version,
            ) if row else None

    async def put(self, inst, *, tenant_id: str = TENANT) -> None:
        async with self.sf() as session:
            row = await session.get(WorkflowInstance, inst.id)
            if row is not None:
                row.state = inst.state
                row.context = dict(inst.context)
                row.updated_at = NOW
                await session.commit()


async def _admin_engine():
    parts = urlsplit(PG_URL or "")
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    return create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))


@pytest_asyncio.fixture
async def pg():
    """One scratch database per test, dropped afterwards."""
    import uuid

    name = f"ff_links_{uuid.uuid4().hex[:10]}"
    admin = await _admin_engine()
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await admin.dispose()

    engine = create_async_engine(
        urlunsplit(urlsplit(PG_URL)._replace(path=f"/{name}"))
        .replace("postgresql://", "postgresql+asyncpg://")
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        admin = await _admin_engine()
        async with admin.connect() as conn:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
            ), {"n": name})
            await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
        await admin.dispose()


@pytest.fixture
def defs():
    return Definitions({
        "1": _load("child_v1.json"),
        "2": _load("child_v2.json"),
    })


@pytest.fixture
def parent_wd():
    return _load("parent.json")


async def _start(parent_wd, defs, store, links, audit, *, depth=0, body=None):
    """Fire the parent into its subworkflow state and run the spawn handler."""
    parent = new_instance(parent_wd, initial_context={"claim_id": "C-1"})
    result = await fire(parent_wd, parent, "begin", tenant_id=TENANT)
    envelope = next(e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start")
    payload = dict(envelope.body)
    payload["depth"] = depth
    if body:
        payload.update(body)
    from types import SimpleNamespace
    child_id = await handle_subworkflow_start(
        SimpleNamespace(body=payload, tenant_id=envelope.tenant_id),
        instances=store, definitions=defs, links=links, now=NOW, audit=audit,
    )
    return parent, child_id, envelope


async def _counts(sf):
    async with sf() as session:
        children = await session.scalar(
            select(func.count()).select_from(WorkflowInstance).where(
                WorkflowInstance.def_key == "child"
            )
        )
        links = await session.scalar(
            select(func.count()).select_from(WorkflowInstanceLink)
        )
    return children, links


@pytest.mark.asyncio
async def test_start_pins_version(pg, defs, parent_wd):
    """Publish child v1, spawn, publish v2: the link keeps v1."""
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    _, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    defs.current = "2"
    link = await links.for_child(child_id)
    assert link.child_def_version == "1"
    child = await store.get_for_tenant(child_id)
    assert child.def_version == "1"


@pytest.mark.asyncio
async def test_start_is_idempotent(pg, defs, parent_wd):
    """Running the handler twice for the same parent state writes one child/link."""
    from types import SimpleNamespace

    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, envelope = await _start(parent_wd, defs, store, links, audit)
    again = await handle_subworkflow_start(
        SimpleNamespace(body=dict(envelope.body), tenant_id=envelope.tenant_id),
        instances=store, definitions=defs, links=links, now=NOW, audit=audit,
    )
    assert again is None
    children, link_count = await _counts(pg)
    assert (children, link_count) == (1, 1)
    assert audit.kinds.count("subworkflow.started") == 1
    assert parent.state == "waiting"


@pytest.mark.asyncio
async def test_child_success_fires_complete(pg, defs, parent_wd):
    """terminal_success moves the parent on and the mapped output is present."""
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    child = await store.get_for_tenant(child_id)
    child.context["score"] = 7
    child.state = "terminal_success"
    await store.put(child)

    result = await on_child_terminal(
        child, instances=store, links=links, definitions=defs, now=NOW, audit=audit,
    )
    assert result is not None and result["event"] == "subworkflow_complete"
    assert result["payload"]["output"] == {"result": 7}

    mapped = apply_output_mapping(
        {"result": "context.score"}, child.context, parent.context
    )
    assert mapped["result"] == 7
    fired = await fire(parent_wd, parent, "subworkflow_complete",
                       payload=result["payload"], tenant_id=TENANT)
    assert fired.instance.state == "done"
    assert "subworkflow.completed" in audit.kinds


@pytest.mark.asyncio
async def test_child_failure_fires_failed(pg, defs, parent_wd):
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    child = await store.get_for_tenant(child_id)
    child.state = "terminal_fail"
    await store.put(child)
    result = await on_child_terminal(
        child, instances=store, links=links, definitions=defs, now=NOW, audit=audit,
    )
    assert result["event"] == "subworkflow_failed"
    fired = await fire(parent_wd, parent, "subworkflow_failed",
                       payload=result["payload"], tenant_id=TENANT)
    assert fired.instance.state == "failed"


@pytest.mark.asyncio
async def test_terminate_cancels_child(pg, defs, parent_wd):
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    from types import SimpleNamespace

    await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": parent.id, "state": "waiting",
                              "close_policy": "terminate", "tenant_id": TENANT}),
        instances=store, links=links, now=NOW, audit=audit,
    )
    child = await store.get_for_tenant(child_id)
    assert child.state == "terminal_fail"
    (link,) = [await links.for_child(child_id)]
    assert link.status == "cancelled" and link.closed_at is not None
    assert "subworkflow.terminate" in audit.kinds
    # A stale close for an unknown link is a no-op.
    await links.set_closed("missing-link-id", NOW)


@pytest.mark.asyncio
async def test_request_cancel_fires_on_child(pg, defs, parent_wd):
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    fired: list[tuple[Any, ...]] = []

    async def fire_event(instance_id, event, *, idempotency_key, tenant_id):
        fired.append((instance_id, event, idempotency_key, tenant_id))
        child = await store.get_for_tenant(instance_id)
        child.state = "terminal_fail"
        await store.put(child)

    from types import SimpleNamespace

    policy = await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": parent.id, "state": "waiting",
                              "close_policy": "request_cancel", "tenant_id": TENANT}),
        instances=store, links=links, now=NOW, audit=audit, fire_event=fire_event,
    )
    assert policy == "request_cancel"
    assert fired == [(child_id, "parent_cancelled", f"sub:cancel:{(await links.for_child(child_id)).id}", TENANT)]
    assert (await links.for_child(child_id)).status == "running"
    assert "subworkflow.request_cancel" in audit.kinds


@pytest.mark.asyncio
async def test_abandon_leaves_child_running(pg, defs, parent_wd):
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    from types import SimpleNamespace

    # Unknown close policies leave the running link alone.
    unknown = await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": parent.id, "state": "waiting",
                              "close_policy": "unknown", "tenant_id": TENANT}),
        instances=store, links=links, now=NOW, audit=audit,
    )
    assert unknown == "unknown"
    await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": parent.id, "state": "waiting",
                              "close_policy": "abandon"}),
        instances=store, links=links, now=NOW, audit=audit,
    )
    child = await store.get_for_tenant(child_id)
    assert child.state == "a"
    link = await links.for_child(child_id)
    assert link.status == "cancelled" and link.closed_at is not None
    child.state = "terminal_success"
    assert await on_child_terminal(
        child, instances=store, links=links, definitions=defs, now=NOW, audit=audit,
    ) is None
    assert "subworkflow.late_completion" in audit.kinds


@pytest.mark.asyncio
async def test_late_completion_recorded(pg, defs, parent_wd):
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent, child_id, _ = await _start(parent_wd, defs, store, links, audit)
    from types import SimpleNamespace

    await handle_subworkflow_close(
        SimpleNamespace(body={"parent_instance_id": parent.id, "state": "waiting",
                              "close_policy": "terminate", "tenant_id": TENANT}),
        instances=store, links=links, now=NOW, audit=audit,
    )
    child = await store.get_for_tenant(child_id)
    child.state = "terminal_success"
    result = await on_child_terminal(
        child, instances=store, links=links, definitions=defs, now=NOW, audit=audit,
    )
    assert result is None
    assert audit.kinds.count("subworkflow.late_completion") == 1
    children, link_count = await _counts(pg)
    assert (children, link_count) == (1, 1)


@pytest.mark.asyncio
async def test_depth_five_chain(pg, defs, parent_wd):
    """Five children spawn; the sixth creates no row and fires depth_exceeded."""
    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    ff.reset_to_fakes()
    spawned = []
    parents = []
    for depth in range(5):
        parent, child_id, _ = await _start(
            parent_wd, defs, store, links, audit, depth=depth,
        )
        assert child_id is not None
        spawned.append(child_id)
        parents.append(parent)

    sixth = new_instance(parent_wd, initial_context={
        "claim_id": "C-6", "__subworkflow_depth__": 5,
    })
    result = await fire(parent_wd, sixth, "begin", tenant_id=TENANT)
    assert not any(e.kind == "wf.subworkflow.start" for e in result.outbox_envelopes)
    failures = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.fail_local"]
    assert len(failures) == 1 and failures[0].body["reason"] == "depth_exceeded"
    from flowforge_sqlalchemy.subworkflow_links import handle_subworkflow_fail_local
    local = await handle_subworkflow_fail_local(failures[0], now=NOW, audit=audit)
    assert local == {"event": "subworkflow_failed",
                     "payload": {"reason": "depth_exceeded"}}
    fired = await fire(parent_wd, sixth, "subworkflow_failed",
                       payload={"reason": "depth_exceeded"}, tenant_id=TENANT)
    assert fired.instance.state == "failed"
    assert "depth_exceeded" in audit.kinds or "subworkflow.failed" in audit.kinds

    children, link_count = await _counts(pg)
    assert children == 5 and link_count == 5
    async with pg() as session:
        child_ids = (await session.execute(select(WorkflowInstance.id).where(
            WorkflowInstance.def_key == "child"
        ))).scalars().all()
    assert set(child_ids) == set(spawned)


@pytest.mark.asyncio
async def test_host_depth_guard_rejects_legacy_envelope(pg, defs, parent_wd):
    """Legacy hosts that send an oversized child depth get no child row."""
    from types import SimpleNamespace

    from flowforge_sqlalchemy.subworkflow_links import handle_subworkflow_fail_local

    store, links, audit = InstanceStore(pg), SqlAlchemySubworkflowLinks(pg), AuditRecorder()
    parent = new_instance(parent_wd, initial_context={"claim_id": "C-9"})
    envelope = SimpleNamespace(
        body={"parent_instance_id": parent.id, "return_state": "waiting",
              "subworkflow_key": "child", "depth": 6},
        tenant_id=TENANT,
    )
    refused = await handle_subworkflow_start(
        envelope, instances=store, definitions=defs, links=links,
        now=NOW, audit=audit,
    )
    assert refused["reason"] == "depth_exceeded"
    assert await _counts(pg) == (0, 0)
    no_audit = await handle_subworkflow_start(
        envelope, instances=store, definitions=defs, links=links, now=NOW,
    )
    assert no_audit == refused
    # fail_local without an audit sink is still a pure event translation.
    local = await handle_subworkflow_fail_local(
        SimpleNamespace(body={"reason": "depth_exceeded", "parent_instance_id": parent.id}),
        now=NOW,
    )
    assert local["event"] == "subworkflow_failed"
