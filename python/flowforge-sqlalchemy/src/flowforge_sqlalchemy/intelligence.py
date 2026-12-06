"""Process intelligence: mining, custom KPIs, and prediction (P2).

All functions work from the append-only ``workflow_events`` log and the
hourly ``workflow_metrics_rollup``. Dynamic SQL identifiers come only
from frozen allow-lists; values are always bound parameters.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from statistics import median
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, func, select, text


class KpiMetric(StrEnum):
    ENTERED = "entered"
    EXITED = "exited"
    DWELL = "dwell"
    BREACH = "breach"
    FAILURE = "failure"


class KpiGroupBy(StrEnum):
    STATE = "state"
    DEFINITION = "def_key"


class KpiAggregate(StrEnum):
    SUM = "sum"
    AVG = "avg"


from .rollup import WorkflowMetricsRollup

_METRIC_COLUMNS = {
    KpiMetric.ENTERED: WorkflowMetricsRollup.entered_count,
    KpiMetric.EXITED: WorkflowMetricsRollup.exited_count,
    KpiMetric.DWELL: WorkflowMetricsRollup.dwell_seconds_sum,
    KpiMetric.BREACH: WorkflowMetricsRollup.breach_count,
    KpiMetric.FAILURE: WorkflowMetricsRollup.failure_count,
}
_GROUP_COLUMNS = {
    KpiGroupBy.STATE: WorkflowMetricsRollup.state,
    KpiGroupBy.DEFINITION: WorkflowMetricsRollup.def_key,
}
_AGGREGATES = {KpiAggregate.SUM: func.sum, KpiAggregate.AVG: func.avg}


class KpiSpec(BaseModel):
    """A user-defined KPI over the rollup table. Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    name: str = Field(min_length=1, max_length=128)
    metric: KpiMetric
    group_by: KpiGroupBy
    aggregate: KpiAggregate = KpiAggregate.SUM
    def_key: str | None = None
    hours: int = Field(default=24, ge=1, le=720)


@dataclass(frozen=True)
class CaseEvent:
    case_id: str
    activity: str
    occurred_at: datetime
    seq: int = 0


@dataclass(frozen=True)
class Variant:
    activities: tuple[str, ...]
    cases: int

    def as_dict(self) -> dict[str, Any]:
        return {"activities": list(self.activities), "cases": self.cases}


@dataclass(frozen=True)
class ConformanceGap:
    activities: tuple[str, ...]
    cases: int

    def as_dict(self) -> dict[str, Any]:
        return {"activities": list(self.activities), "cases": self.cases}


def case_traces(events: Sequence[CaseEvent]) -> dict[str, tuple[str, ...]]:
    """Group events by case, ordered by time then sequence number."""
    grouped: dict[str, list[CaseEvent]] = defaultdict(list)
    for event in events:
        grouped[event.case_id].append(event)
    return {
        case_id: tuple(
            e.activity for e in sorted(grouped[case_id], key=lambda e: (e.occurred_at, e.seq))
        )
        for case_id in grouped
    }


def discover_variants(events: Sequence[CaseEvent]) -> list[Variant]:
    """Frequency-ranked process variants; ties broken lexicographically."""
    counts = Counter(case_traces(events).values())
    return [
        Variant(activities=trace, cases=count)
        for trace, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def directly_follows(events: Sequence[CaseEvent]) -> dict[tuple[str, str], int]:
    """Edge counts for the directly-follows graph."""
    edges: Counter[tuple[str, str]] = Counter()
    for trace in case_traces(events).values():
        edges.update(zip(trace, trace[1:]))
    return dict(edges)


def conformance_gaps(
    events: Sequence[CaseEvent], allowed: Sequence[Sequence[str]],
) -> list[ConformanceGap]:
    """Variants not present in the allowed-path catalogue."""
    allowed_set = {tuple(path) for path in allowed}
    return [
        ConformanceGap(activities=variant.activities, cases=variant.cases)
        for variant in discover_variants(events)
        if variant.activities not in allowed_set
    ]


def _as_datetime(value: Any) -> datetime:
    """Coerce SQLite's deprecated string timestamps to aware datetimes."""
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


async def load_case_events(
    session: Any, *, tenant_id: str, def_key: str,
    since: datetime | None = None, until: datetime | None = None,
) -> list[CaseEvent]:
    """Read mining events from the durable event log, scoped by tenant."""
    clauses = [
        "i.tenant_id = :tenant", "i.def_key = :def_key",
    ]
    params: dict[str, Any] = {"tenant": tenant_id, "def_key": def_key}
    if since is not None:
        clauses.append("e.occurred_at >= :since")
        params["since"] = since
    if until is not None:
        clauses.append("e.occurred_at <= :until")
        params["until"] = until
    rows = await session.execute(
        text(
            "SELECT e.instance_id, e.event, e.occurred_at, e.seq "
            "FROM workflow_events e JOIN workflow_instances i "
            "ON i.tenant_id = e.tenant_id AND i.id = e.instance_id "
            "WHERE " + " AND ".join(clauses) + " ORDER BY e.occurred_at, e.seq"
        ),
        params,
    )
    return [
        CaseEvent(
            case_id=str(row[0]), activity=str(row[1]),
            occurred_at=_as_datetime(row[2]), seq=int(row[3]),
        )
        for row in rows
    ]


def kpi_statement(spec: KpiSpec, *, tenant_id: str) -> Select[Any]:
    """Build a whitelisted Core query: identifiers never come from user text."""
    column = _METRIC_COLUMNS[spec.metric]
    group = _GROUP_COLUMNS[spec.group_by]
    aggregate = _AGGREGATES[spec.aggregate]
    since = (
        datetime.now(timezone.utc) - timedelta(hours=spec.hours)
    ).replace(minute=0, second=0, microsecond=0)
    statement = (
        select(group.label("bucket"), aggregate(column).label("value"))
        .where(WorkflowMetricsRollup.tenant_id == tenant_id)
        .where(WorkflowMetricsRollup.bucket_start >= since)
        .group_by(group)
        .order_by(group)
    )
    if spec.def_key:
        statement = statement.where(WorkflowMetricsRollup.def_key == spec.def_key)
    return statement


async def evaluate_kpi(session: Any, spec: KpiSpec, *, tenant_id: str) -> list[dict[str, Any]]:
    """Execute a KPI spec against the rollup table."""
    result = await session.execute(kpi_statement(spec, tenant_id=tenant_id))
    return [{"bucket": row[0], "value": float(row[1])} for row in result]


def predict_remaining_seconds(
    current: Sequence[str],
    histories: Mapping[tuple[str, ...], Sequence[float]],
    *,
    default_seconds: float,
) -> float:
    """Median remaining duration of historical cases with the same prefix.

    Falls back to the *default_seconds* when the prefix never completed.
    """
    matches = [
        remaining
        for trace, durations in histories.items()
        if trace[: len(current)] == tuple(current)
        for remaining in durations
    ]
    return float(median(matches)) if matches else float(default_seconds)


def risk_score(trace: Sequence[str], *, deviant: Sequence[str], breaches: int) -> float:
    """0-1 risk from observed deviation markers and SLA breaches."""
    hits = sum(1 for activity in trace if activity in deviant)
    score = min(1.0, (hits + breaches) / 10.0)
    return round(score, 3)
