"""Deployment rollout domain + durable store (real SQLite, no mocks)."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.deployments import (
    CANARY_STEPS,
    DeploymentRequest,
    PipelineStage,
    RolloutStatus,
    RolloutStrategy,
    SqlAlchemyDeploymentStore,
    bucket_for,
    ensure_transition,
    gates_for,
    next_percentage,
    run_stage,
    select_version,
)


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _request(key: str = "claim", strategy: RolloutStrategy = RolloutStrategy.CANARY) -> DeploymentRequest:
    return DeploymentRequest(
        def_key=key, blue_version="1.0.0", green_version="2.0.0",
        strategy=strategy, requested_by="ops@example.test",
    )


def test_bucket_for_is_stable_and_bounded():
    assert bucket_for("subject-1") == bucket_for("subject-1")
    assert 0 <= bucket_for("subject-2") < 100
    assert bucket_for("subject-1") != bucket_for("subject-2")


def test_select_version_strategies():
    assert select_version(blue="b", green="g", strategy="immediate", percentage=0, subject="s") == "g"
    assert select_version(blue="b", green="g", strategy="blue_green", percentage=99, subject="s") == "b"
    assert select_version(blue="b", green="g", strategy="blue_green", percentage=100, subject="s") == "g"
    assert select_version(blue="b", green="g", strategy="canary", percentage=0, subject="s") == "b"
    assert select_version(blue="b", green="g", strategy="canary", percentage=100, subject="s") == "g"
    subject = next(s for s in (f"sub-{i}" for i in range(500)) if bucket_for(s) < 5)
    assert select_version(blue="b", green="g", strategy="canary", percentage=5, subject=subject) == "g"
    other = next(s for s in (f"sub-{i}" for i in range(500)) if bucket_for(s) >= 95)
    assert select_version(blue="b", green="g", strategy="canary", percentage=5, subject=other) == "b"


def test_next_percentage_steps_and_clamps():
    assert [next_percentage(n) for n in (0, 5, 25, 50)] == list(CANARY_STEPS)
    assert next_percentage(100) == 100


def test_transitions_are_guarded():
    ensure_transition(RolloutStatus.PREPARED, RolloutStatus.RUNNING)
    ensure_transition(RolloutStatus.RUNNING, RolloutStatus.PAUSED)
    ensure_transition(RolloutStatus.RUNNING, RolloutStatus.ROLLED_BACK)
    ensure_transition(RolloutStatus.PAUSED, RolloutStatus.RUNNING)
    with pytest.raises(ValueError, match="illegal rollout transition"):
        ensure_transition(RolloutStatus.COMPLETED, RolloutStatus.RUNNING)
    with pytest.raises(ValueError):
        ensure_transition(RolloutStatus.PREPARED, RolloutStatus.COMPLETED)


def test_stage_gates_and_custom_check():
    assert gates_for(PipelineStage.VALIDATE) == ("schema_valid", "semver_valid")
    assert gates_for(PipelineStage.DONE) == ()
    failed = run_stage(PipelineStage.VALIDATE, {"schema_valid": True})
    assert failed.passed is False and failed.failed_gates == ("semver_valid",)
    passed = run_stage(PipelineStage.VALIDATE, {"schema_valid": True, "semver_valid": True})
    assert passed.passed and passed.next_stage is PipelineStage.BUILD
    budget = {"error_budget_ok": 4.0}
    numeric = run_stage(
        PipelineStage.CANARY, budget,
        check=lambda key: budget[key] < 5.0,
    )
    assert numeric.passed
    done = run_stage(PipelineStage.DONE, {})
    assert done.passed and done.next_stage is PipelineStage.DONE


@pytest.mark.asyncio
async def test_store_crud_and_resolution(sf):
    store = SqlAlchemyDeploymentStore(sf)
    record = await store.create(_request(), tenant_id="t1")
    assert record.status == RolloutStatus.PREPARED.value
    assert record.id and record.canary_percentage == 0

    assert (await store.get(record.id, tenant_id="t1")).def_key == "claim"
    assert await store.get(record.id, tenant_id="t2") is None
    assert len(await store.list(tenant_id="t1")) == 1
    assert len(await store.list(tenant_id="t1", def_key="claim")) == 1
    assert await store.list(tenant_id="t1", def_key="other") == []

    # Idle: no rollout yet, so the caller's pinned version stands.
    assert await store.resolve_version(
        tenant_id="t1", def_key="claim", subject="s", fallback="1.0.0"
    ) == "1.0.0"

    record.status = RolloutStatus.RUNNING.value
    record.canary_percentage = 100
    await store.save(record)

    active = await store.active_for(tenant_id="t1", def_key="claim")
    assert active is not None and active.id == record.id
    assert await store.resolve_version(
        tenant_id="t1", def_key="claim", subject="s", fallback="1.0.0"
    ) == "2.0.0"
    assert await store.active_for(tenant_id="t1", def_key="other") is None


@pytest.mark.asyncio
async def test_tenant_isolation(sf):
    store = SqlAlchemyDeploymentStore(sf)
    await store.create(_request("shared"), tenant_id="t1")
    assert await store.list(tenant_id="t2") == []
