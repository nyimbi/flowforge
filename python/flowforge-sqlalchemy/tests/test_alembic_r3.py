from __future__ import annotations

import importlib.util
from pathlib import Path


def test_r3_module_loads():
    p = Path(__file__).resolve().parents[1] / "src" / "flowforge_sqlalchemy" / "alembic_bundle" / "versions" / "r3_scheduler_timers.py"
    spec = importlib.util.spec_from_file_location("r3", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "r3_scheduler_timers"
    assert mod.down_revision == "r2_workflow_tasks"
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)


import os
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")


def _engine(url: str):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid

    name = f"ff_r3_{uuid.uuid4().hex[:10]}"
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


@pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")
@pytest.mark.asyncio
async def test_upgrade_then_downgrade_clean():
    from flowforge_sqlalchemy.alembic_bundle.versions import r3_scheduler_timers

    engine, name = await _scratch()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r3_scheduler_timers.upgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert {"workflow_schedules", "workflow_timers", "workflow_escalation_runs"} <= tables
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r3_scheduler_timers.downgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert "workflow_schedules" not in tables
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")
@pytest.mark.asyncio
async def test_unique_schedule_key_rejects_duplicate():
    from flowforge_sqlalchemy.alembic_bundle.versions import r3_scheduler_timers

    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r3_scheduler_timers.upgrade)
        async with engine.begin() as conn:
            await conn.execute(text(
                "INSERT INTO workflow_schedules "
                "(id, tenant_id, def_key, trigger_id, kind, next_fire_at) "
                "VALUES ('s1','t1','d','nightly','cron',:now)"
            ), {"now": now})
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO workflow_schedules "
                    "(id, tenant_id, def_key, trigger_id, kind, next_fire_at) "
                    "VALUES ('s2','t1','d','nightly','cron',:now)"
                ), {"now": now})
    finally:
        await engine.dispose()
        await _drop(name)
