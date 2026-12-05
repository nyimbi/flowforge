"""The outbox worker reports every row outcome to the metrics port.

Each outcome is a real run against an aiosqlite table with a real handler.
The metrics sink is the in-repo InMemoryMetrics fake.
"""

from __future__ import annotations

import dataclasses

import aiosqlite

from flowforge import config as ff
from flowforge.ports.types import OutboxEnvelope
from flowforge.testing.port_fakes import InMemoryMetrics
from flowforge_outbox_pg.registry import HandlerRegistry

from .test_worker import _make_worker


def _env(kind: str, tenant: str = "t1") -> OutboxEnvelope:
    return OutboxEnvelope(kind=kind, tenant_id=tenant, body={})


async def _run_with_metrics(reg: HandlerRegistry, envelopes: list[OutboxEnvelope], *, max_retries: int) -> InMemoryMetrics:
    metrics = InMemoryMetrics()
    async with aiosqlite.connect(":memory:") as conn:
        worker = await _make_worker(conn, reg, max_retries=max_retries)
        for env in envelopes:
            await worker.enqueue(env)
        with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
            await worker.run_once()
    return metrics


def _count(metrics: InMemoryMetrics, name: str) -> list[dict[str, str]]:
    return [labels for n, _, labels in metrics.points if n == name]


async def test_each_outcome_is_counted_under_its_own_metric():
    reg = HandlerRegistry()

    async def ok(env: OutboxEnvelope) -> None:
        return None

    async def flaky(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("ok.event", ok)
    reg.register("flaky.event", flaky)

    metrics = await _run_with_metrics(
        reg,
        [_env("ok.event"), _env("flaky.event"), _env("unrouted.event")],
        max_retries=3,
    )

    assert _count(metrics, "flowforge_outbox_dispatched_total") == [{"tenant_id": "t1"}]
    assert _count(metrics, "flowforge_outbox_retried_total") == [{"tenant_id": "t1"}]
    assert _count(metrics, "flowforge_outbox_no_handler_total") == [{"tenant_id": "t1"}]
    assert _count(metrics, "flowforge_outbox_dead_total") == []


async def test_a_row_that_runs_out_of_retries_is_counted_dead():
    reg = HandlerRegistry()

    async def flaky(env: OutboxEnvelope) -> None:
        raise ValueError("boom")

    reg.register("flaky.event", flaky)

    metrics = await _run_with_metrics(reg, [_env("flaky.event", tenant="t9")], max_retries=0)

    assert _count(metrics, "flowforge_outbox_dead_total") == [{"tenant_id": "t9"}]
    assert _count(metrics, "flowforge_outbox_retried_total") == []


async def test_dispatch_latency_is_recorded_as_a_histogram():
    reg = HandlerRegistry()

    async def ok(env: OutboxEnvelope) -> None:
        return None

    reg.register("ok.event", ok)
    metrics = await _run_with_metrics(reg, [_env("ok.event")], max_retries=3)

    names = [name for name, _, _ in metrics.histograms]
    assert names == ["flowforge_outbox_dispatch_seconds"]
    assert metrics.histograms[0][1] >= 0.0
