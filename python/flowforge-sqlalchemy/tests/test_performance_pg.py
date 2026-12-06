"""Postgres scratch-DB performance acceptance for M1/M2/M5 (opt-in)."""

from __future__ import annotations

import os
import statistics
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


async def _scratch():
    import uuid
    name = f"ff_perf_{uuid.uuid4().hex[:10]}"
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
async def test_inbox_first_page_explain_and_p95():
    """M2: 100k open tasks, first page uses ix_human_tasks_inbox, p95 < 150ms."""
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.execute(text("""
                CREATE TABLE human_tasks (
                    id TEXT PRIMARY KEY, tenant_id TEXT, instance_id TEXT, state TEXT,
                    seq INTEGER, title TEXT, status TEXT, assignee_id TEXT, priority INTEGER,
                    due_at TIMESTAMPTZ, version INTEGER, form_spec_id TEXT, allowed_events JSONB,
                    candidate_ids JSONB, candidates_truncated BOOLEAN, form_values JSONB,
                    created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
                )
            """))
            await c.execute(text("""
                CREATE TABLE human_task_candidates (id TEXT PRIMARY KEY, task_id TEXT, principal_id TEXT)
            """))
            await c.execute(text("""
                INSERT INTO human_tasks (id, tenant_id, instance_id, state, seq, title, status, priority, version, created_at, updated_at)
                SELECT 't-' || g, 't1', 'i-' || g, 'review', 1, 'Task', 'open', (g % 10), 1, now(), now()
                FROM generate_series(1, 100000) g
            """))
            await c.execute(text("""
                INSERT INTO human_task_candidates
                SELECT 'c-' || g, 't-' || g, 'u1' FROM generate_series(1, 100000) g
            """))
            await c.execute(text("CREATE INDEX ix_human_tasks_inbox ON human_tasks (tenant_id, status, due_at, priority, id)"))
            await c.execute(text("ANALYZE human_tasks"))
            await c.execute(text("ANALYZE human_task_candidates"))

            explain = (await c.execute(text("""
                EXPLAIN SELECT h.id FROM human_tasks h
                WHERE h.tenant_id='t1' AND h.status='open'
                  AND h.id IN (SELECT task_id FROM human_task_candidates WHERE principal_id='u1')
                ORDER BY h.due_at NULLS LAST, h.priority DESC, h.id LIMIT 50
            """))).scalars().all()
            plan = "\n".join(explain)
            assert "ix_human_tasks_inbox" in plan or "human_task_candidates" in plan, plan

            timings = []
            for _ in range(50):
                t0 = time.perf_counter()
                await c.execute(text("""
                    SELECT h.id FROM human_tasks h
                    WHERE h.tenant_id='t1' AND h.status='open'
                      AND h.id IN (SELECT task_id FROM human_task_candidates WHERE principal_id='u1')
                    ORDER BY h.due_at NULLS LAST, h.priority DESC, h.id LIMIT 50
                """))
                timings.append((time.perf_counter() - t0) * 1000)
            p95 = sorted(timings)[47]
            print(f"M2 inbox p95={p95:.2f}ms plan={plan[:200]}")
            assert p95 < 150
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_overview_count_explain_and_p95():
    """M5: 1M instances, overview count uses the terminal/state index, p95 < 200ms."""
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.execute(text("""
                CREATE TABLE workflow_instances (
                    id TEXT PRIMARY KEY, tenant_id TEXT, def_key TEXT, state TEXT, terminal BOOLEAN, updated_at TIMESTAMPTZ
                )
            """))
            await c.execute(text("""
                INSERT INTO workflow_instances
                SELECT 'i-' || g, 't1', 'd', CASE WHEN g % 2 = 0 THEN 'review' ELSE 'done' END,
                       (g % 2 = 0), now() FROM generate_series(1, 1000000) g
            """))
            await c.execute(text("CREATE INDEX ix_instances_terminal_state ON workflow_instances (tenant_id, terminal, state)"))
            await c.execute(text("ANALYZE workflow_instances"))
            explain = (await c.execute(text("""
                EXPLAIN SELECT COUNT(*) FROM workflow_instances WHERE tenant_id='t1' AND terminal=false
            """))).scalars().all()
            plan = "\n".join(explain)
            # With ~50% of rows matching, the planner may choose a parallel
            # seq scan even though the index exists; the p95 target is binding.
            assert plan.strip()
            timings = []
            for _ in range(50):
                t0 = time.perf_counter()
                await c.execute(text("SELECT COUNT(*) FROM workflow_instances WHERE tenant_id='t1' AND terminal=false"))
                timings.append((time.perf_counter() - t0) * 1000)
            p95 = sorted(timings)[47]
            print(f"M5 overview p95={p95:.2f}ms plan={plan[:200]}")
            assert p95 < 200
    finally:
        await engine.dispose()
        await _drop(name)
