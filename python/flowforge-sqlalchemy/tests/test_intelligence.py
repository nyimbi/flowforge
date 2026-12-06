"""Process intelligence: pure mining math + real SQLite rollup/event reads."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.intelligence import (
    CaseEvent,
    KpiAggregate,
    KpiGroupBy,
    KpiMetric,
    KpiSpec,
    case_traces,
    conformance_gaps,
    directly_follows,
    discover_variants,
    evaluate_kpi,
    kpi_statement,
    load_case_events,
    predict_remaining_seconds,
    risk_score,
)


T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
RECENT = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text(
            "INSERT INTO workflow_instances (id, tenant_id, def_key, def_version, "
            "subject_kind, state, terminal, context, created_at) VALUES "
            "('c1','t1','claim','1','s','done',1,'{}',:at),"
            "('c2','t1','claim','1','s','done',1,'{}',:at),"
            "('c3','t1','claim','1','s','done',1,'{}',:at),"
            "('c4','t2','claim','1','s','done',1,'{}',:at)"
        ), {"at": T0})
        rows = [
            ("c1", "start", T0, 1), ("c1", "review", T0 + timedelta(minutes=2), 2),
            ("c2", "start", T0 + timedelta(minutes=3), 1), ("c2", "review", T0 + timedelta(minutes=5), 2),
            ("c3", "start", T0 + timedelta(minutes=6), 1), ("c3", "reject", T0 + timedelta(minutes=7), 2),
            ("c4", "start", T0 + timedelta(minutes=8), 1),
        ]
        for case_id, activity, at, seq in rows:
            tenant = "t2" if case_id == "c4" else "t1"
            await conn.execute(text(
                "INSERT INTO workflow_events (id, tenant_id, instance_id, seq, event, "
                "occurred_at, payload) VALUES (:id, :tenant, :case, :seq, :event, :at, '{}')"
            ), {"id": f"e-{case_id}-{seq}", "tenant": tenant, "case": case_id,
                "seq": seq, "event": activity, "at": at})
        await conn.execute(text(
            "INSERT INTO workflow_metrics_rollup (tenant_id, bucket_start, def_key, state, "
            "entered_count, exited_count, dwell_seconds_sum, dwell_seconds_count, "
            "breach_count, failure_count) VALUES "
            "('t1', :bucket, 'claim', 'review', 3, 2, 120.0, 2, 1, 0),"
            "('t1', :bucket, 'claim', 'start', 3, 3, 60.0, 3, 0, 1),"
            "('t2', :bucket, 'claim', 'review', 1, 1, 10.0, 1, 0, 0)"
        ), {"bucket": RECENT})
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _events() -> list[CaseEvent]:
    return [
        CaseEvent("c1", "review", T0 + timedelta(minutes=2), 2),
        CaseEvent("c1", "start", T0, 1),
        CaseEvent("c2", "start", T0 + timedelta(minutes=3), 1),
        CaseEvent("c2", "review", T0 + timedelta(minutes=5), 2),
        CaseEvent("c3", "start", T0 + timedelta(minutes=6), 1),
        CaseEvent("c3", "reject", T0 + timedelta(minutes=7), 2),
    ]


def test_case_traces_order_and_variants():
    traces = case_traces(_events())
    assert traces["c1"] == ("start", "review")
    variants = discover_variants(_events())
    assert variants[0].activities == ("start", "review") and variants[0].cases == 2
    assert variants[1].activities == ("start", "reject") and variants[1].cases == 1
    assert variants[0].as_dict()["cases"] == 2


def test_directly_follows_and_conformance():
    edges = directly_follows(_events())
    assert edges[("start", "review")] == 2
    assert ("review", "start") not in edges
    gaps = conformance_gaps(_events(), [("start", "review")])
    assert len(gaps) == 1 and gaps[0].activities == ("start", "reject")
    assert gaps[0].as_dict()["cases"] == 1
    assert conformance_gaps(_events(), [("start", "review"), ("start", "reject")]) == []


def test_prediction_uses_prefix_history_and_default():
    histories = {
        ("start", "review"): [120.0, 180.0],
        ("start", "reject"): [60.0],
    }
    assert predict_remaining_seconds(["start"], histories, default_seconds=999) == 120.0
    assert predict_remaining_seconds(["start", "reject"], histories, default_seconds=999) == 60.0
    assert predict_remaining_seconds(["unknown"], histories, default_seconds=42) == 42.0


def test_timestamp_coercion():
    from flowforge_sqlalchemy.intelligence import _as_datetime

    assert _as_datetime(T0) == T0
    assert _as_datetime("2026-01-01T00:00:00+00:00") == T0
    assert _as_datetime("2026-01-01T00:00:00").tzinfo == timezone.utc


def test_risk_score_is_bounded():
    assert risk_score(["a", "bad", "bad"], deviant=["bad"], breaches=0) == 0.2
    assert risk_score(["bad"] * 20, deviant=["bad"], breaches=20) == 1.0


@pytest.mark.asyncio
async def test_load_case_events_tenant_and_time_filters(sf):
    async with sf() as session:
        all_rows = await load_case_events(session, tenant_id="t1", def_key="claim")
        assert len(all_rows) == 6
        assert [e.activity for e in all_rows if e.case_id == "c1"] == ["start", "review"]
        other = await load_case_events(session, tenant_id="t2", def_key="claim")
        assert len(other) == 1
        since = await load_case_events(
            session, tenant_id="t1", def_key="claim",
            since=T0 + timedelta(minutes=4), until=T0 + timedelta(minutes=5, seconds=30),
        )
        assert {e.case_id for e in since} == {"c2"}
        assert await load_case_events(session, tenant_id="t1", def_key="other") == []


def test_kpi_statement_is_whitelisted_and_bounded():
    spec = KpiSpec(name="reviews", metric=KpiMetric.DWELL, group_by=KpiGroupBy.STATE,
                   aggregate=KpiAggregate.AVG, hours=48)
    statement = kpi_statement(spec, tenant_id="t1")
    sql = str(statement)
    assert "avg(workflow_metrics_rollup.dwell_seconds_sum)" in sql
    assert "workflow_metrics_rollup.state AS bucket" in sql
    params = statement.compile().params
    assert params["tenant_id_1"] == "t1"
    window = (datetime.now(timezone.utc) - params["bucket_start_1"]).total_seconds()
    assert 47 * 3600 <= window <= 49 * 3600
    assert "def_key" not in sql.split("WHERE")[1].split("GROUP BY")[0]
    scoped = KpiSpec(name="reviews", metric=KpiMetric.BREACH, group_by=KpiGroupBy.DEFINITION,
                     def_key="claim")
    scoped_params = kpi_statement(scoped, tenant_id="t1").compile().params
    assert scoped_params["def_key_1"] == "claim"


@pytest.mark.asyncio
async def test_evaluate_kpi(sf):
    async with sf() as session:
        spec = KpiSpec(name="entered", metric=KpiMetric.ENTERED, group_by=KpiGroupBy.STATE)
        items = await evaluate_kpi(session, spec, tenant_id="t1")
        assert {row["bucket"]: row["value"] for row in items} == {"review": 3.0, "start": 3.0}
