from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge.ports.task_inbox import HumanTaskSpec
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox


@pytest_asyncio.fixture
async def inbox():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield SqlAlchemyTaskInbox(sf)
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_and_list(inbox):
    spec = HumanTaskSpec(instance_id="i1", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    assert tid
    views, cur = await inbox.list(tenant_id="t1", principal_id="u1", scope="all", status="open", limit=10, cursor=None)
    assert len(views) == 1
    assert views[0].id == tid


@pytest.mark.asyncio
async def test_claim_and_complete(inbox):
    spec = HumanTaskSpec(instance_id="i1", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    v = await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    assert v.status == "claimed"
    v2 = await inbox.complete(task_id=tid, tenant_id="t1", principal_id="u1", decision="approve", values={}, now=datetime.now(timezone.utc))
    assert v2.status == "completed"


@pytest.mark.asyncio
async def test_claim_release_cancel(inbox):
    spec = HumanTaskSpec(instance_id="i2", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    v = await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    assert v.status == "claimed"
    v2 = await inbox.release(task_id=tid, tenant_id="t1", principal_id="u1", now=datetime.now(timezone.utc))
    assert v2.status == "open"
    n = await inbox.cancel(instance_id="i2", state="review", seq=1, now=datetime.now(timezone.utc))
    assert n == 1
