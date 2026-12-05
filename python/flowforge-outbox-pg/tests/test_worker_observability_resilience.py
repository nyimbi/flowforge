"""Metrics, heartbeat, and Postgres lease paths: failures never stall the drain."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime
from typing import Any

import aiosqlite

from flowforge import config as ff
from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_outbox_pg.worker import DrainWorker

from .test_worker import _FakePgConn, _make_worker


class _BrokenMetrics:
    def emit(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("metrics backend down")

    def record_histogram(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("histogram backend down")


class _NoHistogramMetrics:
    def emit(self, *args: Any, **kwargs: Any) -> None:
        return None


async def test_a_failing_metrics_backend_does_not_stall_outcome_reporting():
    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, HandlerRegistry())
        with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
            worker._emit_outcome("t1", "dispatched")
            worker._observe_histogram("flowforge_outbox_dispatch_seconds", "t1", 0.5)


async def test_a_metrics_port_without_histograms_is_skipped_silently():
    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, HandlerRegistry())
        with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_NoHistogramMetrics())):
            worker._observe_histogram("flowforge_outbox_dispatch_seconds", "t1", 0.5)


async def test_a_missed_lease_renewal_is_logged_and_the_heartbeat_keeps_going():
    class _FlakyRenewConn(_FakePgConn):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        async def execute(self, sql: str, *args: Any) -> None:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("connection blip")
            await super().execute(sql, *args)

    conn = _FlakyRenewConn()
    worker = DrainWorker(conn, HandlerRegistry(), sqlite_compat=False, lock_window_seconds=0.06)
    heartbeat = asyncio.create_task(worker._heartbeat("row-1"))
    await asyncio.sleep(0.2)
    heartbeat.cancel()
    await asyncio.gather(heartbeat, return_exceptions=True)

    assert conn.calls >= 2
    assert conn.executed, "renewal after the failed attempt must still reach the database"


async def test_postgres_lease_renewal_passes_a_native_timestamp():
    conn = _FakePgConn()
    worker = DrainWorker(conn, HandlerRegistry(), sqlite_compat=False)

    await worker._renew_lease("row-7")

    sql, args = conn.executed[-1]
    assert "locked_until = $1" in sql
    assert isinstance(args[0], datetime)
    assert args[1] == "row-7"
