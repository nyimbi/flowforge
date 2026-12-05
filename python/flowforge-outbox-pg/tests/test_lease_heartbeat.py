"""A long-running handler keeps its outbox lease, so no second worker takes it.

The lease window is one second and the handler runs for 1.5 seconds. Without
renewal the lease expires mid-dispatch and a second worker on the same table
reclaims the row. The test runs the second worker from inside the handler.
"""

from __future__ import annotations

import asyncio

import aiosqlite

from flowforge.ports.types import OutboxEnvelope
from flowforge_outbox_pg.registry import HandlerRegistry

from .test_worker import _make_worker


async def test_a_slow_handler_keeps_its_lease_and_is_not_dispatched_twice():
    reg = HandlerRegistry()
    calls: list[str] = []
    seen_by_second_worker: list[int] = []

    async with aiosqlite.connect(":memory:") as conn:
        first = await _make_worker(conn, reg, max_retries=3, lock_window_seconds=1)
        second = await _make_worker(conn, reg, max_retries=3, lock_window_seconds=1)

        async def slow(env: OutboxEnvelope) -> None:
            calls.append(env.kind)
            await asyncio.sleep(1.5)
            if len(calls) == 1:
                result = await second.run_once()
                seen_by_second_worker.append(result.dispatched)

        reg.register("slow.event", slow)
        await first.enqueue(OutboxEnvelope(kind="slow.event", tenant_id="t1", body={}))

        result = await first.run_once()

        assert calls == ["slow.event"]
        assert seen_by_second_worker == [0]
        assert result.dispatched == 1
