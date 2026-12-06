"""U2-3: r4 human-task migration against a real Postgres scratch database."""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


def _engine(url: str):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid

    name = f"ff_r4_{uuid.uuid4().hex[:10]}"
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


def _ops(sync_conn, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    ctx = MigrationContext.configure(sync_conn)
    operations = Operations(ctx)
    with operations.context(ctx):
        fn()


@pytest.mark.asyncio
async def test_upgrade_downgrade_round_trip():
    from flowforge_sqlalchemy.alembic_bundle.versions import r4_human_tasks

    engine, name = await _scratch()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r4_human_tasks.upgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert {"human_tasks", "human_task_candidates", "human_task_delegations"} <= tables
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r4_human_tasks.downgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert "human_tasks" not in tables
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_duplicate_task_for_same_state_seq_rejected():
    from datetime import datetime, timezone

    from flowforge_sqlalchemy.alembic_bundle.versions import r4_human_tasks

    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r4_human_tasks.upgrade)
        async with engine.begin() as conn:
            for task_id in ("t1",):
                await conn.execute(text(
                    "INSERT INTO human_tasks "
                    "(id, tenant_id, instance_id, state, seq, title, allowed_events, "
                    "form_values, status, priority, created_at, updated_at) "
                    "VALUES (:id, 't1', 'i1', 'review', 1, 'Review', '[]', '{}', "
                    "'open', 0, :now, :now)"
                ), {"id": task_id, "now": now})
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO human_tasks "
                    "(id, tenant_id, instance_id, state, seq, title, allowed_events, "
                    "form_values, status, priority, created_at, updated_at) "
                    "VALUES ('t2', 't1', 'i1', 'review', 1, 'Review', '[]', '{}', "
                    "'open', 0, :now, :now)"
                ), {"now": now})
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_priority_out_of_range_rejected():
    from datetime import datetime, timezone

    from flowforge_sqlalchemy.alembic_bundle.versions import r4_human_tasks

    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r4_human_tasks.upgrade)
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO human_tasks "
                    "(id, tenant_id, instance_id, state, seq, title, allowed_events, "
                    "form_values, status, priority, created_at, updated_at) "
                    "VALUES ('t1', 't1', 'i1', 'review', 1, 'Review', '[]', '{}', "
                    "'open', 11, :now, :now)"
                ), {"now": now})
    finally:
        await engine.dispose()
        await _drop(name)
