"""U3-4: r5 subworkflow link migration on a real Postgres scratch database."""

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

    name = f"ff_r5_{uuid.uuid4().hex[:10]}"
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
    from flowforge_sqlalchemy.alembic_bundle.versions import r5_subworkflow_links

    engine, name = await _scratch()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r5_subworkflow_links.upgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert "workflow_instance_links" in tables
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r5_subworkflow_links.downgrade)
            tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        assert "workflow_instance_links" not in tables
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_one_running_child_per_parent_state_rejected():
    from flowforge_sqlalchemy.alembic_bundle.versions import r5_subworkflow_links

    engine, name = await _scratch()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_ops, r5_subworkflow_links.upgrade)
        async with engine.begin() as conn:
            await conn.execute(text(
                "INSERT INTO workflow_instance_links "
                "(id, parent_instance_id, child_instance_id, state, parent_def_key, "
                "child_def_key, child_def_version, status) "
                "VALUES ('l1', 'p1', 'c1', 'review', 'p', 'c', '1', 'running')"
            ))
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO workflow_instance_links "
                    "(id, parent_instance_id, child_instance_id, state, parent_def_key, "
                    "child_def_key, child_def_version, status) "
                    "VALUES ('l2', 'p1', 'c2', 'review', 'p', 'c', '1', 'running')"
                ))
        # A closed link does not occupy the slot.
        async with engine.begin() as conn:
            await conn.execute(text(
                "UPDATE workflow_instance_links SET status = 'cancelled' WHERE id = 'l1'"
            ))
            await conn.execute(text(
                "INSERT INTO workflow_instance_links "
                "(id, parent_instance_id, child_instance_id, state, parent_def_key, "
                "child_def_key, child_def_version, status) "
                "VALUES ('l3', 'p1', 'c3', 'review', 'p', 'c', '1', 'running')"
            ))
    finally:
        await engine.dispose()
        await _drop(name)
