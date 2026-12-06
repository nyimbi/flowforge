"""U5-5: operator actions over a real Postgres scratch database."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.dsl import WorkflowDef
from flowforge_fastapi import (
    StaticPrincipalExtractor,
    StaticTenantResolver,
    mount_routers,
    reset_state,
)
from flowforge_fastapi.ops_actions import OpsActions, OpsContext
from flowforge_fastapi.registry import IdempotencyStore
from flowforge.ports.types import AuditEvent, Principal

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


def _engine(url: str):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid

    name = f"ff_ops_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await admin.dispose()
    return _engine(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", ""))), name


async def _drop(name: str):
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
        ), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await admin.dispose()


class Settings:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    async def get(self, key: str):
        return self.enabled if key == "ops.enabled" else None


class Rbac:
    async def has_permission(self, principal, permission, scope):
        return permission == "workflow.ops.act"


class Definitions:
    def __init__(self, wd: WorkflowDef) -> None:
        self.wd = wd

    def get(self, key: str, version: str):
        return self.wd if key == self.wd.key else None


class SqlAudit:
    def __init__(self, sf) -> None:
        self.sf = sf

    async def record(self, event: AuditEvent) -> str:
        async with self.sf() as session:
            await session.execute(text(
                "INSERT INTO audit_events (id, kind, tenant_id, subject_id, actor_user_id, payload, occurred_at) "
                "VALUES (:id, :kind, :tenant, :subject, :actor, :payload, :at)"
            ), {
                "id": event.kind + ":" + event.subject_id + ":" + str(len(event.kind)),
                "kind": event.kind, "tenant": event.tenant_id,
                "subject": event.subject_id, "actor": event.actor_user_id,
                "payload": __import__("json").dumps(event.payload), "at": event.occurred_at,
            })
            await session.commit()
        return event.kind


@pytest.fixture
async def ops_db():
    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE outbox (
                id TEXT PRIMARY KEY, tenant_id TEXT, kind TEXT, body JSONB,
                status TEXT, retries INTEGER DEFAULT 0,
                created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
                locked_until TIMESTAMPTZ, last_error TEXT,
                correlation_id TEXT, dedupe_key TEXT
            )
        """))
        await conn.execute(text("""
            CREATE TABLE workflow_instances (
                id TEXT PRIMARY KEY, tenant_id TEXT, def_key TEXT, def_version TEXT,
                subject_kind TEXT, state TEXT, terminal BOOLEAN,
                context JSONB, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
            )
        """))
        await conn.execute(text("""
            CREATE TABLE audit_events (
                id TEXT PRIMARY KEY, kind TEXT, tenant_id TEXT, subject_id TEXT,
                actor_user_id TEXT, payload JSONB, occurred_at TIMESTAMPTZ
            )
        """))
        await conn.execute(text("""
            CREATE TABLE workflow_instance_quarantine (
                id TEXT PRIMARY KEY, tenant_id TEXT, instance_id TEXT,
                reason TEXT, created_at TIMESTAMPTZ, cleared_at TIMESTAMPTZ
            )
        """))
        await conn.execute(text(
            "INSERT INTO outbox (id, tenant_id, kind, body, status, created_at, updated_at) "
            "VALUES ('fresh','t1','wf.ai.call','{}','in_flight',:now,:now), "
            "('stale','t1','wf.ai.call','{}','in_flight',:old,:old), "
            "('dead','t1','wf.ai.call','{}','dead',:old,:old)"
        ), {"now": now, "old": now - timedelta(seconds=600)})
        await conn.execute(text(
            "INSERT INTO workflow_instances "
            "(id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at) "
            "VALUES ('i1','t1','d','1','s','review',false,:ctx,:now,:now), "
            "('i2','t1','d','1','s','done',true,'{}',:now,:now)"
        ), {"now": now, "ctx": '{"__subworkflow_depth__": 1}'})
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sf
    finally:
        await engine.dispose()
        await _drop(name)


def _wd():
    return WorkflowDef.model_validate({
        "key": "d", "version": "1", "subject_kind": "s", "initial_state": "review",
        "states": [
            {"name": "review", "kind": "manual_review"},
            {"name": "done", "kind": "terminal_success"},
        ],
        "transitions": [{"id": "t1", "from_state": "review", "to_state": "done", "event": "go"}],
    })


async def _client(sf, *, enabled=True, idem=None, audit=None, actions=None):
    reset_state()
    app = FastAPI()
    idem = idem or IdempotencyStore()
    audit = audit or SqlAudit(sf)
    ctx = OpsContext(
        session_factory=sf, settings=Settings(enabled), rbac=Rbac(),
        audit=audit, idempotency=idem, definitions=Definitions(_wd()),
        tenant_id="t1", principal_id="u1",
    )
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
        idempotency_store=idem,
        rbac_resolver=Rbac(),
        ops_settings=Settings(enabled),
        ops_audit=audit,
        ops_definitions=Definitions(_wd()),
        ops_actions=actions or OpsActions(ctx),
    )
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def _audit_rows(sf, kind):
    async with sf() as session:
        return (await session.execute(text(
            "SELECT * FROM audit_events WHERE kind = :kind"
        ), {"kind": kind})).mappings().all()


@pytest.mark.asyncio
async def test_retry_only_in_flight_stale(ops_db):
    async with await _client(ops_db) as client:
        fresh = await client.post(
            "/ops/outbox/fresh/retry-dispatch", json={},
            headers={"Idempotency-Key": "k-fresh"},
        )
        stale = await client.post(
            "/ops/outbox/stale/retry-dispatch", json={},
            headers={"Idempotency-Key": "k-stale"},
        )
    assert fresh.status_code == 409 and stale.status_code == 200
    async with ops_db() as session:
        status = (await session.execute(text(
            "SELECT status FROM outbox WHERE id = 'stale'"
        ))).scalar_one()
    assert status == "pending"
    assert len(await _audit_rows(ops_db, "ops.retry_dispatch")) == 1


@pytest.mark.asyncio
async def test_force_transition_needs_reason(ops_db):
    async with await _client(ops_db) as client:
        response = await client.post(
            "/ops/instances/i1/force-transition",
            json={"to_state": "done", "reason": "123456789"},
            headers={"Idempotency-Key": "k-short"},
        )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_force_transition_writes_audit_and_envelope(ops_db):
    async with await _client(ops_db) as client:
        response = await client.post(
            "/ops/instances/i1/force-transition",
            json={"to_state": "done", "reason": "operator decision recorded"},
            headers={"Idempotency-Key": "k-force"},
        )
    assert response.status_code == 200, response.text
    assert len(await _audit_rows(ops_db, "ops.force_transition")) == 1
    async with ops_db() as session:
        row = (await session.execute(text(
            "SELECT state, context FROM workflow_instances WHERE id = 'i1'"
        ))).mappings().one()
    assert row["state"] == "done"
    assert row["context"]["ops_history"] == ["ops:force:review->done"]


@pytest.mark.asyncio
async def test_edit_context_dry_run_changes_nothing(ops_db):
    patch = [{"op": "add", "path": "/claim", "value": "C-9"}]
    async with await _client(ops_db) as client:
        response = await client.post(
            "/ops/instances/i1/edit-context",
            json={"patch": patch, "dry_run": True},
            headers={"Idempotency-Key": "k-dry"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "dry_run"
    assert await _audit_rows(ops_db, "ops.edit_context") == []
    async with ops_db() as session:
        context = (await session.execute(text(
            "SELECT context FROM workflow_instances WHERE id = 'i1'"
        ))).scalar_one()
    assert "claim" not in context


@pytest.mark.asyncio
async def test_edit_context_rejects_reserved_keys(ops_db):
    patch = [{"op": "add", "path": "/__subworkflow_depth__", "value": 9}]
    async with await _client(ops_db) as client:
        response = await client.post(
            "/ops/instances/i1/edit-context", json={"patch": patch},
            headers={"Idempotency-Key": "k-reserved"},
        )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_action_idempotent(ops_db):
    idem = IdempotencyStore()
    async with await _client(ops_db, idem=idem) as client:
        for _ in range(2):
            response = await client.post(
                "/ops/outbox/stale/retry-dispatch", json={},
                headers={"Idempotency-Key": "k-same"},
            )
            assert response.status_code == 200
    assert len(await _audit_rows(ops_db, "ops.retry_dispatch")) == 1


@pytest.mark.asyncio
async def test_ops_disabled_returns_404(ops_db):
    async with await _client(ops_db, enabled=False) as client:
        response = await client.post(
            "/ops/outbox/stale/retry-dispatch", json={},
            headers={"Idempotency-Key": "k-off"},
        )
    assert response.status_code == 404
    assert await _audit_rows(ops_db, "ops.retry_dispatch") == []


@pytest.mark.asyncio
async def test_requeue_dead_and_conflict(ops_db):
    async with await _client(ops_db) as client:
        ok = await client.post(
            "/ops/outbox/dead/requeue-dead", json={},
            headers={"Idempotency-Key": "k-dead"},
        )
        conflict = await client.post(
            "/ops/outbox/fresh/requeue-dead", json={},
            headers={"Idempotency-Key": "k-not-dead"},
        )
        unknown = await client.post(
            "/ops/outbox/missing/requeue-dead", json={},
            headers={"Idempotency-Key": "k-missing"},
        )
    assert ok.status_code == 200 and conflict.status_code == 409
    assert unknown.status_code == 409


@pytest.mark.asyncio
async def test_force_transition_rejects_unknown_and_terminal(ops_db):
    async with await _client(ops_db) as client:
        unknown = await client.post(
            "/ops/instances/nope/force-transition",
            json={"to_state": "done", "reason": "operator decision recorded"},
            headers={"Idempotency-Key": "k-unknown-inst"},
        )
        terminal = await client.post(
            "/ops/instances/i2/force-transition",
            json={"to_state": "done", "reason": "operator decision recorded"},
            headers={"Idempotency-Key": "k-terminal"},
        )
        bad_state = await client.post(
            "/ops/instances/i1/force-transition",
            json={"to_state": "missing", "reason": "operator decision recorded"},
            headers={"Idempotency-Key": "k-bad-state"},
        )
    assert unknown.status_code == 409
    assert terminal.status_code == 409
    assert bad_state.status_code == 422


@pytest.mark.asyncio
async def test_edit_context_errors_and_commit(ops_db):
    async with await _client(ops_db) as client:
        bad_shape = await client.post(
            "/ops/instances/i1/edit-context", json={"patch": "not-a-list"},
            headers={"Idempotency-Key": "k-bad-shape"},
        )
        bad_patch = await client.post(
            "/ops/instances/i1/edit-context",
            json={"patch": [{"op": "remove", "path": "/missing"}]},
            headers={"Idempotency-Key": "k-bad-patch"},
        )
        unknown = await client.post(
            "/ops/instances/nope/edit-context", json={"patch": []},
            headers={"Idempotency-Key": "k-unknown-edit"},
        )
        commit = await client.post(
            "/instances/i1/edit-context",
            json={"patch": [{"op": "add", "path": "/claim", "value": "C-2"}]},
            headers={"Idempotency-Key": "k-commit"},
        )
    assert bad_shape.status_code == 422
    assert bad_patch.status_code == 422
    assert unknown.status_code == 409
    assert commit.status_code == 200 and commit.json()["status"] == "ok"
    assert len(await _audit_rows(ops_db, "ops.edit_context")) == 1


@pytest.mark.asyncio
async def test_suspend_and_resume(ops_db):
    async with await _client(ops_db) as client:
        suspended = await client.post(
            "/ops/actions/i1/suspend", json={},
            headers={"Idempotency-Key": "k-suspend"},
        )
        resumed = await client.post(
            "/ops/actions/i1/resume", json={},
            headers={"Idempotency-Key": "k-resume"},
        )
    assert suspended.status_code == 200 and resumed.status_code == 200
    assert len(await _audit_rows(ops_db, "ops.suspend")) == 1
    assert len(await _audit_rows(ops_db, "ops.resume")) == 1


@pytest.mark.asyncio
async def test_dispatch_validation_and_helpers(ops_db):
    ctx = OpsContext(session_factory=ops_db, tenant_id="t1")
    actions = OpsActions(ctx)
    from flowforge_fastapi.ops_actions import OpsConflict, OpsValidation, _aware, _digest

    with pytest.raises(OpsValidation):
        await actions.apply(action="unknown", instance_id="i1")
    with pytest.raises(OpsValidation):
        await actions.apply(action="retry_dispatch")
    with pytest.raises(OpsValidation):
        await actions.apply(action="force_transition")
    assert _aware("2026-12-06T00:00:00+00:00").tzinfo is not None
    assert _aware(datetime(2026, 12, 6)).tzinfo is not None
    assert len(_digest({"b": 1, "a": 2})) == 64
    with pytest.raises(OpsConflict):
        await actions.retry_dispatch(outbox_id="missing")


@pytest.mark.asyncio
async def test_rbac_and_gates(ops_db):
    class Deny:
        async def has_permission(self, principal, permission, scope):
            return False

    reset_state()
    app = FastAPI()
    idem = IdempotencyStore()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=ops_db,
        idempotency_store=idem,
        rbac_resolver=Deny(),
        ops_settings=Settings(True),
        ops_audit=SqlAudit(ops_db),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        denied = await client.post(
            "/ops/outbox/stale/retry-dispatch", json={},
            headers={"Idempotency-Key": "k-deny"},
        )
        no_key = await client.post("/ops/outbox/stale/retry-dispatch", json={})
    assert denied.status_code == 403 and no_key.status_code == 400


@pytest.mark.asyncio
async def test_direct_action_paths_cover_branches(ops_db):
    from flowforge_fastapi.ops_actions import OpsConflict, OpsValidation

    class Hub:
        def __init__(self):
            self.events = []

        async def publish(self, event):
            self.events.append(event)

    hub = Hub()
    ctx = OpsContext(
        session_factory=ops_db, audit=None, hub=hub,
        definitions=Definitions(_wd()), tenant_id="t1",
    )
    actions = OpsActions(ctx)

    # No audit sink: both audit helpers are no-ops.
    await actions._audit("x", "i1", {})
    await actions._state_changed("i1", to_state="done", reason="r")
    assert hub.events[0]["kind"] == "wf.state_changed"

    # Outbox conflicts: wrong status and not stale.
    with pytest.raises(OpsConflict):
        await actions.retry_dispatch(outbox_id="fresh")
    with pytest.raises(OpsConflict):
        await actions.requeue_dead(outbox_id="fresh")

    # Force-transition validation and conflict paths.
    with pytest.raises(OpsValidation):
        await actions.force_transition(instance_id="i1", payload={"reason": "x" * 12})
    with pytest.raises(OpsConflict):
        await actions.force_transition(
            instance_id="nope", payload={"to_state": "done", "reason": "x" * 12},
        )
    with pytest.raises(OpsConflict):
        await actions.force_transition(
            instance_id="i2", payload={"to_state": "done", "reason": "x" * 12},
        )
    with pytest.raises(OpsValidation):
        await actions.force_transition(
            instance_id="i1", payload={"to_state": "missing", "reason": "x" * 12},
        )
    ok = await actions.force_transition(
        instance_id="i1", payload={"to_state": "done", "reason": "x" * 12},
    )
    assert ok["status"] == "ok"

    # Edit-context conflict and invalid patch.
    with pytest.raises(OpsConflict):
        await actions.edit_context(instance_id="nope", payload={"patch": []})
    with pytest.raises(OpsValidation):
        await actions.edit_context(
            instance_id="i1",
            payload={"patch": [{"op": "remove", "path": "/absent"}]},
        )


@pytest.mark.asyncio
async def test_router_gates_direct(ops_db):
    from fastapi import FastAPI
    from flowforge_fastapi.ops_actions import OpsDisabled
    from flowforge_fastapi.ops_router import build_ops_router

    class DisabledActions:
        async def apply(self, **kwargs):
            raise OpsDisabled("disabled by action")

    # No settings / no idempotency: both guards fall through.
    app = FastAPI()
    app.include_router(build_ops_router(session_factory=ops_db))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.post("/ops/outbox/stale/retry-dispatch", json={})).status_code == 200

    # Same key with a different fingerprint conflicts.
    app2 = FastAPI()
    idem = IdempotencyStore()
    app2.include_router(build_ops_router(session_factory=ops_db, idempotency=idem))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url="http://test"
    ) as client:
        first = await client.post(
            "/ops/outbox/stale/retry-dispatch", json={"a": 1},
            headers={"Idempotency-Key": "same-key"},
        )
        conflict = await client.post(
            "/ops/outbox/dead/requeue-dead", json={"a": 2},
            headers={"Idempotency-Key": "same-key"},
        )
    assert first.status_code == 200 and conflict.status_code == 409

    # No idem but a real action adapter: _record falls through early.
    app_noidem = FastAPI()
    app_noidem.include_router(build_ops_router(
        session_factory=ops_db,
        actions=OpsActions(OpsContext(session_factory=ops_db, tenant_id="t1")),
    ))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_noidem), base_url="http://test"
    ) as client:
        assert (await client.post(
            "/ops/outbox/dead/requeue-dead", json={}
        )).status_code == 200

    # OpsDisabled from the action adapter maps to 404.
    app3 = FastAPI()
    idem3 = IdempotencyStore()
    app3.include_router(build_ops_router(
        session_factory=ops_db, idempotency=idem3, actions=DisabledActions(),
    ))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app3), base_url="http://test"
    ) as client:
        disabled = await client.post(
            "/ops/outbox/stale/retry-dispatch", json={},
            headers={"Idempotency-Key": "k-disabled-action"},
        )
    assert disabled.status_code == 404


@pytest.mark.asyncio
async def test_action_alias_routes_and_direct_success(ops_db):
    from flowforge_fastapi.ops_actions import OpsActions, OpsContext

    async with await _client(ops_db) as client:
        alias = await client.post(
            "/instances/i1/force-transition",
            json={"to_state": "done", "reason": "operator decision recorded"},
            headers={"Idempotency-Key": "k-alias-force"},
        )
    assert alias.status_code == 200

    actions = OpsActions(OpsContext(session_factory=ops_db, tenant_id="t1"))
    assert (await actions.requeue_dead(outbox_id="dead"))["status"] == "ok"
    assert (await actions.retry_dispatch(outbox_id="stale"))["status"] == "ok"
    assert (await actions.edit_context(
        instance_id="i1", payload={"patch": [{"op": "add", "path": "/x", "value": 1}]},
    ))["status"] == "ok"
    assert (await actions.edit_context(
        instance_id="i1", payload={"patch": [], "dry_run": True},
    ))["status"] == "dry_run"
    no_defs = OpsActions(OpsContext(session_factory=ops_db, tenant_id="t1"))
    assert (await no_defs.force_transition(
        instance_id="i1", payload={"to_state": "any", "reason": "x" * 12},
    ))["status"] == "ok"
