"""M2 named cases from the sota-parity spec."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.task_inbox import (
    HumanTaskSpec,
    TaskConflict,
    TaskInvalid,
    TaskNotAllowed,
)
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox


@pytest_asyncio.fixture
async def inbox(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'tasks.db'}", future=True
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    async with sf() as session:
        for task_id, instance_id in (("t1", "i1"), ("t2", "i2")):
            row = _row(task_id, instance_id)
            session.add(row)
            from flowforge_sqlalchemy.human_task_models import HumanTaskCandidate
            session.add(HumanTaskCandidate(id=f"c-{task_id}", task_id=task_id, principal_id="u1"))
        await session.commit()
    yield SqlAlchemyTaskInbox(sf)
    await engine.dispose()


def _row(task_id, instance_id):
    from flowforge_sqlalchemy.human_task_models import HumanTask, HumanTaskCandidate

    task = HumanTask(
        id=task_id, tenant_id="t1", instance_id=instance_id,
        state="review", seq=1, title="Review", status="open",
        allowed_events=["approve"], candidate_ids=["u1"], version=1,
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    return task


def _now():
    return datetime.now(timezone.utc)


@pytest.mark.asyncio
async def test_claim_409_on_stale_version(inbox):
    with pytest.raises(TaskConflict):
        await inbox.claim(task_id="t1", tenant_id="t1", principal_id="u1",
                          expected_version=99, now=_now())


@pytest.mark.asyncio
async def test_claim_requires_idempotency_key(inbox):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge.ports.types import Principal
    from flowforge_fastapi import StaticPrincipalExtractor, build_tasks_router
    from flowforge.ports.types import Principal

    app = FastAPI()
    app.include_router(build_tasks_router(
        inbox=inbox,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
    ))
    client = TestClient(app)
    response = client.post(
        "/tasks/t1/claim",
        json={"expected_version": 1, "principal_id": "u1"},
        headers={"X-Principal": "u1"},
    )
    assert response.status_code in (400, 403)


@pytest.mark.asyncio
async def test_complete_422_carries_field_list(inbox):
    from flowforge.ports.task_inbox import FieldError

    await inbox.claim(task_id="t1", tenant_id="t1", principal_id="u1",
                      expected_version=1, now=_now())
    with pytest.raises(TaskInvalid) as exc:
        await inbox.complete(task_id="t1", tenant_id="t1", principal_id="u1",
                             decision="not-allowed", values={}, now=_now())
    assert any(isinstance(error, FieldError) and error.field == "decision"
               for error in exc.value.errors)


@pytest.mark.asyncio
async def test_complete_moves_instance(inbox):
    await inbox.claim(task_id="t1", tenant_id="t1", principal_id="u1",
                      expected_version=1, now=_now())
    view = await inbox.complete(task_id="t1", tenant_id="t1", principal_id="u1",
                                decision="approve", values={"x": 1}, now=_now())
    assert view.status == "completed"


@pytest.mark.asyncio
async def test_double_complete_idempotent(inbox):
    await inbox.claim(task_id="t1", tenant_id="t1", principal_id="u1",
                      expected_version=1, now=_now())
    first = await inbox.complete(task_id="t1", tenant_id="t1", principal_id="u1",
                                 decision="approve", values={}, now=_now())
    second = await inbox.complete(task_id="t1", tenant_id="t1", principal_id="u1",
                                  decision="approve", values={}, now=_now())
    assert first.id == second.id and second.status == "completed"


@pytest.mark.asyncio
async def test_delegate_refused_after_until(inbox):
    await inbox.claim(task_id="t2", tenant_id="t1", principal_id="u1",
                      expected_version=1, now=_now())
    with pytest.raises(TaskInvalid):
        await inbox.delegate(task_id="t2", tenant_id="t1",
                             from_principal_id="u1", to_principal_id="u2",
                             until=_now() - timedelta(seconds=1), now=_now())


@pytest.mark.asyncio
async def test_delegation_over_14_days_refused(inbox):
    await inbox.claim(task_id="t2", tenant_id="t1", principal_id="u1",
                      expected_version=1, now=_now())
    with pytest.raises(TaskInvalid):
        await inbox.delegate(task_id="t2", tenant_id="t1",
                             from_principal_id="u1", to_principal_id="u2",
                             until=_now() + timedelta(days=15), now=_now())


@pytest.mark.asyncio
async def test_list_403_for_all_without_permission(inbox):
    class Rbac:
        async def has_permission(self, principal, permission, scope):
            return False

    from flowforge_sqlalchemy.task_inbox import SqlAlchemyTaskInbox

    denied = SqlAlchemyTaskInbox(inbox._sf, rbac=Rbac())
    with pytest.raises(TaskNotAllowed):
        await denied.list(tenant_id="t1", principal_id="u2", scope="all",
                          status="open", limit=10, cursor=None)
