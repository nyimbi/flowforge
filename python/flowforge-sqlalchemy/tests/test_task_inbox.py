"""U2-5: task inbox adapter against a real Postgres scratch database."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.task_inbox import (
    HumanTaskSpec,
    TaskConflict,
    TaskNotAllowed,
)
from flowforge.ports.types import AuditEvent
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


def _engine(url: str):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid

    name = f"ff_tasks_{uuid.uuid4().hex[:10]}"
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


class AuditLog:
    def __init__(self, sf):
        self.sf = sf

    async def record(self, event: AuditEvent) -> str:
        async with self.sf() as session:
            await session.execute(text(
                "INSERT INTO audit_events (id, kind, tenant_id, subject_id, payload, occurred_at) "
                "VALUES (:id, :kind, :tenant, :subject, '{}', :at)"
            ), {
                "id": f"{event.kind}:{event.subject_id}:{len(event.kind)}",
                "kind": event.kind, "tenant": event.tenant_id,
                "subject": event.subject_id, "at": event.occurred_at,
            })
            await session.commit()
        return event.kind


class Rbac:
    async def has_permission(self, principal, permission, scope):
        return permission == "workflow.task.claim"


@pytest.fixture
async def task_db():
    engine, name = await _scratch()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text(
            "CREATE TABLE audit_events (id TEXT PRIMARY KEY, kind TEXT, "
            "tenant_id TEXT, subject_id TEXT, payload JSONB, occurred_at TIMESTAMPTZ)"
        ))
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sf
    finally:
        await engine.dispose()
        await _drop(name)


def _inbox(sf):
    return SqlAlchemyTaskInbox(sf, rbac=Rbac(), audit=AuditLog(sf))


def _spec(*, candidates, seq=1, state="review"):
    return HumanTaskSpec(
        instance_id="i1", tenant_id="t1", def_key="d", state=state, seq=seq,
        title="Review", form_spec_id=None, allowed_events=["approve"],
        form_values={}, due_at=None, candidate_ids=list(candidates),
    )


async def _audit_kinds(sf, kind):
    async with sf() as session:
        return (await session.execute(text(
            "SELECT kind FROM audit_events WHERE kind = :kind"
        ), {"kind": kind})).scalars().all()


@pytest.mark.asyncio
async def test_create_is_idempotent(task_db):
    inbox = _inbox(task_db)
    now = datetime.now(timezone.utc)
    spec = _spec(candidates=["u1"])
    first = await inbox.create(spec, now=now)
    second = await inbox.create(spec, now=now)
    assert first == second
    async with task_db() as session:
        count = (await session.execute(text("SELECT count(*) FROM human_tasks"))).scalar_one()
    assert count == 1


@pytest.mark.asyncio
async def test_candidates_capped_at_500(task_db):
    inbox = _inbox(task_db)
    now = datetime.now(timezone.utc)
    task_id = await inbox.create(
        _spec(candidates=[f"u{i}" for i in range(600)]), now=now,
    )
    async with task_db() as session:
        count = (await session.execute(text(
            "SELECT count(*) FROM human_task_candidates WHERE task_id = :id"
        ), {"id": task_id})).scalar_one()
        truncated = (await session.execute(text(
            "SELECT candidates_truncated FROM human_tasks WHERE id = :id"
        ), {"id": task_id})).scalar_one()
    assert count == 500 and truncated is True
    assert len(await _audit_kinds(task_db, "task.candidates_truncated")) == 1


@pytest.mark.asyncio
async def test_concurrent_claim_one_winner(task_db):
    inbox = _inbox(task_db)
    now = datetime.now(timezone.utc)
    task_id = await inbox.create(_spec(candidates=[f"u{i}" for i in range(10)]), now=now)

    async def claim(principal):
        return await SqlAlchemyTaskInbox(
            task_db, rbac=Rbac(), audit=AuditLog(task_db),
        ).claim(
            task_id=task_id, tenant_id="t1", principal_id=principal,
            expected_version=1, now=now,
        )

    results = await asyncio.gather(
        *(claim(f"u{i}") for i in range(10)), return_exceptions=True
    )
    views = [r for r in results if not isinstance(r, BaseException)]
    conflicts = [r for r in results if isinstance(r, TaskConflict)]
    assert len(views) == 1 and len(conflicts) == 9

    # Canary: without `AND version = :v`, more than one claim succeeds.
    canary_id = await inbox.create(
        _spec(candidates=[f"u{i}" for i in range(10)], seq=2), now=now,
    )
    winners = 0
    for _ in range(2):
        async with task_db() as session:
            result = await session.execute(text(
                "UPDATE human_tasks SET status = 'claimed', version = version + 1 "
                "WHERE id = :id AND tenant_id = 't1'"
            ), {"id": canary_id})
            await session.commit()
            winners += result.rowcount
    # Without the version guard a stale writer is accepted twice.
    assert winners == 2


@pytest.mark.asyncio
async def test_non_candidate_claim_refused(task_db):
    inbox = _inbox(task_db)
    now = datetime.now(timezone.utc)
    task_id = await inbox.create(_spec(candidates=["u1"]), now=now)
    with pytest.raises(TaskNotAllowed):
        await inbox.claim(
            task_id=task_id, tenant_id="t1", principal_id="outsider",
            expected_version=1, now=now,
        )
    async with task_db() as session:
        row = (await session.execute(text(
            "SELECT status, assignee_id, version FROM human_tasks WHERE id = :id"
        ), {"id": task_id})).mappings().one()
    assert row["status"] == "open" and row["assignee_id"] is None and row["version"] == 1


@pytest.mark.asyncio
async def test_release_only_by_assignee(task_db):
    inbox = _inbox(task_db)
    now = datetime.now(timezone.utc)
    task_id = await inbox.create(_spec(candidates=["u1"]), now=now)
    await inbox.claim(
        task_id=task_id, tenant_id="t1", principal_id="u1",
        expected_version=1, now=now,
    )
    with pytest.raises(TaskNotAllowed):
        await inbox.release(
            task_id=task_id, tenant_id="t1", principal_id="u2", now=now,
        )
    view = await inbox.release(
        task_id=task_id, tenant_id="t1", principal_id="u1", now=now,
    )
    assert view.status == "open" and view.assignee_id is None
