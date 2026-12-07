"""Execution policy carried on an outbox envelope: timeout, backoff, and delay.

The engine copies the definition's ``execution`` block into each outbox body
for notify, fork_items, and emit_signal effects. These tests run the same
body through the worker and check what the row looks like afterwards.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import aiosqlite

from flowforge.ports.types import OutboxEnvelope
from flowforge_outbox_pg.pool import ActivityWorkerPool
from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_outbox_pg.worker import DrainWorker

from .test_worker import _FakePgConn, _make_worker, _row_status


def _envelope(kind: str, execution: dict) -> OutboxEnvelope:
    return OutboxEnvelope(kind=kind, tenant_id="t1", body={"execution": execution})


async def _locked_until(conn: aiosqlite.Connection, row_id: str) -> datetime:
    cursor = await conn.execute("SELECT locked_until FROM outbox WHERE id = ?", (row_id,))
    row = await cursor.fetchone()
    await cursor.close()
    return datetime.fromisoformat(row[0])


async def test_timeout_from_policy_turns_slow_handler_into_a_retry():
    reg = HandlerRegistry()

    async def slow(env: OutboxEnvelope) -> None:
        await asyncio.sleep(5)

    reg.register("slow.event", slow)

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=3)
        row_id = await worker.enqueue(_envelope("slow.event", {"timeout_seconds": 1}))

        result = await worker.run_once()

        assert result.retried == 1
        info = await _row_status(conn, row_id)
        assert info["status"] == "pending"
        assert "TimeoutError" in (info["last_error"] or "")


async def test_backoff_from_policy_delays_the_next_attempt():
    reg = HandlerRegistry()

    async def failing(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("flaky.event", failing)

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=3)
        row_id = await worker.enqueue(_envelope("flaky.event", {"backoff_seconds": 10}))

        before = datetime.now(UTC)
        await worker.run_once()

        visible_at = await _locked_until(conn, row_id)
        if visible_at.tzinfo is None:
            visible_at = visible_at.replace(tzinfo=UTC)
        assert visible_at >= before + timedelta(seconds=9)


async def test_delay_applies_only_before_the_first_retry():
    reg = HandlerRegistry()

    async def failing(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("flaky.event", failing)

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=5)
        row_id = await worker.enqueue(_envelope("flaky.event", {"delay_seconds": 7}))

        before = datetime.now(UTC)
        await worker.run_once()
        first = await _locked_until(conn, row_id)
        if first.tzinfo is None:
            first = first.replace(tzinfo=UTC)
        assert first >= before + timedelta(seconds=6)

        # Second failure: delay_seconds no longer applies, so no delay is set.
        await conn.execute("UPDATE outbox SET locked_until = NULL WHERE id = ?", (row_id,))
        await conn.commit()
        await worker.run_once()
        cursor = await conn.execute("SELECT retries, locked_until FROM outbox WHERE id = ?", (row_id,))
        retries, raw_until = await cursor.fetchone()
        await cursor.close()
        assert retries == 2
        assert raw_until is None


async def test_postgres_retry_passes_native_timestamp_not_iso_string():
    conn = _FakePgConn()
    worker = DrainWorker(conn, HandlerRegistry(), sqlite_compat=False)

    await worker._mark_for_retry("row-9", 1, last_error="boom", backoff_seconds=30)

    sql, args = conn.executed[-1]
    assert "locked_until = $2" in sql
    _, locked_until, _, _ = args
    assert isinstance(locked_until, datetime)
    assert locked_until > datetime.now(UTC)


async def test_pool_total_ignores_results_without_numeric_totals():
    pool = ActivityWorkerPool(n_workers=3, conn_factory=AsyncMock(), registry=HandlerRegistry())
    pool._started = True

    counted = MagicMock(spec=["total"])
    counted.total = 4
    text_total = MagicMock(spec=["total"])
    text_total.total = "many"
    processed = MagicMock(spec=["processed"])
    processed.processed = 2

    pool._workers = [AsyncMock(run_once=AsyncMock(return_value=r)) for r in (counted, text_total, processed)]

    assert await pool.run_once() == 6


async def test_exponential_policy_spaces_each_retry_further_apart():
    reg = HandlerRegistry()

    async def failing(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("flaky.event", failing)
    policy = {"backoff_seconds": 10, "backoff_multiplier": 2.0, "max_backoff_seconds": 600}

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=5)
        row_id = await worker.enqueue(_envelope("flaky.event", policy))

        before = datetime.now(UTC)
        await worker.run_once()
        first = await _locked_until(conn, row_id)
        if first.tzinfo is None:
            first = first.replace(tzinfo=UTC)
        assert first >= before + timedelta(seconds=9)
        assert first < before + timedelta(seconds=11)

        await conn.execute("UPDATE outbox SET locked_until = NULL WHERE id = ?", (row_id,))
        await conn.commit()
        before = datetime.now(UTC)
        await worker.run_once()
        second = await _locked_until(conn, row_id)
        if second.tzinfo is None:
            second = second.replace(tzinfo=UTC)
        assert second >= before + timedelta(seconds=19)
        assert second < before + timedelta(seconds=21)


async def test_policy_cap_bounds_an_exponential_retry_delay():
    reg = HandlerRegistry()

    async def failing(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("flaky.event", failing)
    policy = {"backoff_seconds": 10, "backoff_multiplier": 4.0, "max_backoff_seconds": 15}

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=5)
        row_id = await worker.enqueue(_envelope("flaky.event", policy))

        await worker.run_once()
        await conn.execute("UPDATE outbox SET locked_until = NULL WHERE id = ?", (row_id,))
        await conn.commit()
        before = datetime.now(UTC)
        await worker.run_once()

        second = await _locked_until(conn, row_id)
        if second.tzinfo is None:
            second = second.replace(tzinfo=UTC)
        assert second < before + timedelta(seconds=16)


async def test_effect_retry_wins_over_workflow_execution():
    """U06: effect_retry is the first policy level; fields are not merged."""
    reg = HandlerRegistry()

    async def failing(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("effect.retry", failing)
    envelope = OutboxEnvelope(
        kind="effect.retry", tenant_id="t1",
        body={
            "effect_retry": {"max_attempts": 1},
            "execution": {"max_attempts": 9, "backoff_seconds": 1},
        },
    )
    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=9)
        row_id = await worker.enqueue(envelope)
        await worker.run_once()
        info = await _row_status(conn, row_id)
        assert info["status"] == "dead"
