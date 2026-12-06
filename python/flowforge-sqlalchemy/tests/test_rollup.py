from __future__ import annotations

import pytest
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.rollup import WorkflowMetricsRollup, bucket_start, recompute_buckets, upsert_rollup


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def test_bucket_start():
    now = datetime(2026, 1, 1, 13, 37, tzinfo=timezone.utc)
    assert bucket_start(now) == datetime(2026, 1, 1, 13, 0, tzinfo=timezone.utc)
    buckets = recompute_buckets(now)
    assert len(buckets) == 2 and buckets[1] == bucket_start(now)


@pytest.mark.asyncio
async def test_rollup_idempotent(sf):
    now = datetime(2026, 1, 1, 13, 0, tzinfo=timezone.utc)
    async with sf() as s:
        await upsert_rollup(s, tenant_id="t1", bucket=now, def_key="d", state="a", entered=3, exited=3, dwell_sum=3600.0, dwell_count=3)
        await upsert_rollup(s, tenant_id="t1", bucket=now, def_key="d", state="a", entered=3, exited=3, dwell_sum=3600.0, dwell_count=3)
        rows = (await s.execute(select(WorkflowMetricsRollup))).scalars().all()
    assert len(rows) == 1
    assert rows[0].entered_count == 3
    assert Decimal(str(rows[0].dwell_seconds_sum)) == Decimal("3600.000")


def test_rollup_matches_hand_count():
    import asyncio
    from datetime import datetime, timezone
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from flowforge_sqlalchemy.rollup import upsert_rollup

    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        bucket = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        async with sf() as session:
            await upsert_rollup(session, tenant_id="t1", bucket=bucket,
                                def_key="d", state="review", entered=3, exited=2,
                                dwell_sum=120, dwell_count=2, breach=1)
            row = (await session.execute(text(
                "SELECT entered_count, breach_count FROM workflow_metrics_rollup"
            ))).mappings().one()
        await engine.dispose()
        assert row["entered_count"] == 3 and row["breach_count"] == 1

    asyncio.run(run())


def test_final_bucket_not_recomputed():
    from datetime import datetime, timezone

    from flowforge_sqlalchemy.rollup import recompute_buckets

    now = datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)
    buckets = recompute_buckets(now)
    assert buckets == [
        datetime(2026, 6, 1, 11, 0, tzinfo=timezone.utc),
        datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
    ]
