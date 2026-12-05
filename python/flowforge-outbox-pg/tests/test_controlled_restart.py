"""A stopping worker finishes its current row and hands back the rest at once.

Without this, rows claimed in a batch stay in flight until their lease expires,
so a restart delays them by the full lock window.
"""

from __future__ import annotations

import asyncio

import aiosqlite

from flowforge.ports.types import OutboxEnvelope
from flowforge_outbox_pg.registry import HandlerRegistry

from .test_worker import _make_worker


def _env(kind: str) -> OutboxEnvelope:
    return OutboxEnvelope(kind=kind, tenant_id="t1", body={})


async def _statuses(conn: aiosqlite.Connection) -> dict[str, tuple[str, str | None]]:
    cur = await conn.execute("SELECT kind, status, locked_until FROM outbox")
    return {kind: (status, locked) for kind, status, locked in await cur.fetchall()}


async def test_a_stop_during_a_batch_finishes_the_current_row_and_releases_the_rest():
    stop = asyncio.Event()
    handled: list[str] = []
    reg = HandlerRegistry()

    async def first(env: OutboxEnvelope) -> None:
        handled.append(env.kind)
        stop.set()

    async def later(env: OutboxEnvelope) -> None:  # pragma: no cover - must not run
        handled.append(env.kind)

    reg.register("a.event", first)
    reg.register("b.event", later)
    reg.register("c.event", later)

    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg)
        for kind in ("a.event", "b.event", "c.event"):
            await worker.enqueue(_env(kind))
        result = await worker.run_once(stop_event=stop)
        states = await _statuses(conn)

    assert handled == ["a.event"]
    assert result.dispatched == 1
    assert states["a.event"][0] == "dispatched"
    assert states["b.event"] == ("pending", None)
    assert states["c.event"] == ("pending", None)


async def test_a_worker_that_is_already_stopping_claims_nothing():
    stop = asyncio.Event()
    stop.set()
    reg = HandlerRegistry()

    async def ok(env: OutboxEnvelope) -> None:  # pragma: no cover - must not run
        raise AssertionError("a stopping worker must not dispatch")

    reg.register("a.event", ok)
    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg)
        await worker.enqueue(_env("a.event"))
        result = await worker.run_once(stop_event=stop)
        states = await _statuses(conn)

    assert result.total == 0
    assert states["a.event"] == ("pending", None)


async def test_released_rows_are_claimed_by_the_next_worker_without_waiting_for_the_lease():
    stop = asyncio.Event()
    reg = HandlerRegistry()
    seen: list[str] = []

    async def first(env: OutboxEnvelope) -> None:
        seen.append(env.kind)
        stop.set()

    async def ok(env: OutboxEnvelope) -> None:
        seen.append(env.kind)

    reg.register("a.event", first)
    reg.register("b.event", ok)

    async with aiosqlite.connect(":memory:") as conn:
        old = await _make_worker(conn, reg, lock_window_seconds=3600)
        await old.enqueue(_env("a.event"))
        await old.enqueue(_env("b.event"))
        await old.run_once(stop_event=stop)

        new = await _make_worker(conn, reg, lock_window_seconds=3600)
        result = await new.run_once()

    assert result.dispatched == 1
    assert seen == ["a.event", "b.event"]
