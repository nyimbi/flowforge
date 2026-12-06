from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone, timedelta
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


@pytest.mark.asyncio
async def test_claim_version_conflict_and_not_found(inbox):
    from flowforge.ports.task_inbox import TaskConflict, TaskNotFound
    spec = HumanTaskSpec(instance_id="i3", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    with pytest.raises(TaskConflict):
        await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=99, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotFound):
        await inbox.claim(task_id="00000000-0000-7000-8000-000000000099", tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_claim_wrong_status(inbox):
    from flowforge.ports.task_inbox import TaskConflict
    spec = HumanTaskSpec(instance_id="i4", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskConflict):
        await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=2, now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_release_wrong_assignee(inbox):
    from flowforge.ports.task_inbox import TaskNotAllowed
    spec = HumanTaskSpec(instance_id="i5", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.release(task_id=tid, tenant_id="t1", principal_id="u2", now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_complete_wrong_status(inbox):
    from flowforge.ports.task_inbox import TaskConflict, TaskNotAllowed
    spec = HumanTaskSpec(instance_id="i6", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.complete(task_id=tid, tenant_id="t1", principal_id="u1", decision="approve", values={}, now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.complete(task_id=tid, tenant_id="t1", principal_id="u2", decision="approve", values={}, now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_reassign_and_delegate(inbox):
    from flowforge.ports.task_inbox import TaskNotFound, TaskNotAllowed
    spec = HumanTaskSpec(instance_id="i7", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    v = await inbox.reassign(task_id=tid, tenant_id="t1", to_principal_id="u2", now=datetime.now(timezone.utc))
    assert v.assignee_id == "u2"
    with pytest.raises(TaskNotFound):
        await inbox.reassign(task_id="00000000-0000-7000-8000-000000000099", tenant_id="t1", to_principal_id="u2", now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="u1", to_principal_id="u3", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))
    await inbox.delegate(task_id=tid, tenant_id="t1", from_principal_id="u2", to_principal_id="u3", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_wrong_tenant_not_found(inbox):
    from flowforge.ports.task_inbox import TaskNotFound
    spec = HumanTaskSpec(instance_id="i8", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    for coro in [
        inbox.claim(task_id=tid, tenant_id="t2", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc)),
        inbox.release(task_id=tid, tenant_id="t2", principal_id="u1", now=datetime.now(timezone.utc)),
        inbox.reassign(task_id=tid, tenant_id="t2", to_principal_id="u2", now=datetime.now(timezone.utc)),
    ]:
        with pytest.raises(TaskNotFound):
            await coro


@pytest.mark.asyncio
async def test_wrong_tenant_complete_delegate(inbox):
    from flowforge.ports.task_inbox import TaskNotFound
    spec = HumanTaskSpec(instance_id="i9", tenant_id="t1", def_key="d", state="review", seq=1, title="Review", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotFound):
        await inbox.complete(task_id=tid, tenant_id="t2", principal_id="u1", decision="approve", values={}, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotFound):
        await inbox.delegate(task_id=tid, tenant_id="t2", from_principal_id="u1", to_principal_id="u2", until=datetime.now(timezone.utc) + timedelta(days=1), now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_claim_requires_candidate(session_factory):
    from flowforge.ports.task_inbox import HumanTaskSpec, TaskNotAllowed
    inbox = SqlAlchemyTaskInbox(session_factory)
    spec = HumanTaskSpec(instance_id="i-c", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.claim(task_id=tid, tenant_id="t1", principal_id="other", expected_version=1, now=datetime.now(timezone.utc))


class _FakeRbac:
    def __init__(self, allowed):
        self.allowed = allowed

    async def has_permission(self, principal, permission, scope):
        return self.allowed


@pytest.mark.asyncio
async def test_claim_rbac_denied(session_factory):
    from flowforge.ports.task_inbox import HumanTaskSpec, TaskNotAllowed
    inbox = SqlAlchemyTaskInbox(session_factory, rbac=_FakeRbac(False))
    spec = HumanTaskSpec(instance_id="i-r", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    with pytest.raises(TaskNotAllowed):
        await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_claim_rbac_allowed(session_factory):
    from flowforge.ports.task_inbox import HumanTaskSpec
    inbox = SqlAlchemyTaskInbox(session_factory, rbac=_FakeRbac(True))
    spec = HumanTaskSpec(instance_id="i-r2", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    v = await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    assert v.status == "claimed"


@pytest.mark.asyncio
async def test_list_pages_without_duplicates(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory)
    for i in range(120):
        spec = HumanTaskSpec(instance_id=f"i{i}", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=None, candidate_ids=["u1"])
        await inbox.create(spec, now=datetime.now(timezone.utc))
    seen = set()
    cursor = None
    pages = 0
    while True:
        views, cursor = await inbox.list(tenant_id="t1", principal_id="u1", scope="group", limit=50, cursor=cursor)
        pages += 1
        for v in views:
            assert v.id not in seen
            seen.add(v.id)
        if cursor is None:
            break
    assert len(seen) == 120
    assert pages == 3


@pytest.mark.asyncio
async def test_list_bad_cursor(session_factory):
    from flowforge.ports.task_inbox import TaskInvalid
    inbox = SqlAlchemyTaskInbox(session_factory)
    with pytest.raises(TaskInvalid):
        await inbox.list(tenant_id="t1", principal_id="u1", cursor="@@@")


@pytest.mark.asyncio
async def test_list_limit_invalid(session_factory):
    from flowforge.ports.task_inbox import TaskInvalid
    inbox = SqlAlchemyTaskInbox(session_factory)
    with pytest.raises(TaskInvalid):
        await inbox.list(tenant_id="t1", principal_id="u1", limit=101)


@pytest.mark.asyncio
async def test_list_scope_mine(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory)
    spec = HumanTaskSpec(instance_id="i-m", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    views, _ = await inbox.list(tenant_id="t1", principal_id="u1", scope="mine", status="claimed")
    assert any(v.id == tid for v in views)


@pytest.mark.asyncio
async def test_list_scope_all_denied(session_factory):
    from flowforge.ports.task_inbox import TaskNotAllowed
    inbox = SqlAlchemyTaskInbox(session_factory, rbac=_FakeRbac(False))
    with pytest.raises(TaskNotAllowed):
        await inbox.list(tenant_id="t1", principal_id="u1", scope="all")


@pytest.mark.asyncio
async def test_list_cursor_with_due_at(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory)
    for i in range(3):
        spec = HumanTaskSpec(instance_id=f"i-d{i}", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=[], form_values={}, due_at=datetime(2026, 1, i + 1, tzinfo=timezone.utc), candidate_ids=["u1"])
        await inbox.create(spec, now=datetime.now(timezone.utc))
    views, cur = await inbox.list(tenant_id="t1", principal_id="u1", limit=2)
    assert len(views) == 2 and cur
    more, _ = await inbox.list(tenant_id="t1", principal_id="u1", limit=2, cursor=cur)
    assert len(more) == 1


@pytest.mark.asyncio
async def test_list_scope_all_allowed(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory, rbac=_FakeRbac(True))
    views, _ = await inbox.list(tenant_id="t1", principal_id="u1", scope="all")
    assert isinstance(views, list)


@pytest.mark.asyncio
async def test_list_scope_all_no_rbac(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory)
    views, _ = await inbox.list(tenant_id="t1", principal_id="u1", scope="all")
    assert isinstance(views, list)


@pytest.mark.asyncio
async def test_list_unknown_scope(session_factory):
    inbox = SqlAlchemyTaskInbox(session_factory)
    views, _ = await inbox.list(tenant_id="t1", principal_id="u1", scope="bogus")
    assert isinstance(views, list)


@pytest.mark.asyncio
async def test_task_events_published(session_factory):
    class Hub:
        def __init__(self):
            self.events = []

        async def publish(self, envelope):
            self.events.append(envelope)

    hub = Hub()
    inbox = SqlAlchemyTaskInbox(session_factory, hub=hub)
    spec = HumanTaskSpec(instance_id="i-e", tenant_id="t1", def_key="d", state="review", seq=1, title="R", form_spec_id=None, allowed_events=["approve"], form_values={}, due_at=None, candidate_ids=["u1"])
    tid = await inbox.create(spec, now=datetime.now(timezone.utc))
    await inbox.claim(task_id=tid, tenant_id="t1", principal_id="u1", expected_version=1, now=datetime.now(timezone.utc))
    assert any(e["kind"] == "task.claimed" and e["payload"]["version"] == 2 for e in hub.events)
