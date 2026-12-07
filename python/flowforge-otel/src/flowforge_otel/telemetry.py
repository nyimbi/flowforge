"""Privacy-safe product telemetry, funnel/heatmap aggregation and SUS (P5).

This module provides instrumentation only. Real SUS scores, heatmaps and
conversion validation require consenting users and are not fabricated here.
No free-text or raw identifiers leave the process: properties are
allow-listed scalars and session ids are salted hashes.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Awaitable, Callable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field


DEFAULT_ALLOWED_PROPERTIES: frozenset[str] = frozenset({
	"surface", "step", "variant", "result", "error_code",
	"duration_ms", "grid_x", "grid_y", "task_kind",
})


@dataclass(frozen=True)
class TelemetryEvent:
    name: str
    properties: Mapping[str, Any] = field(default_factory=dict)
    consent: bool = False
    session_id: str = ""
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class PrivacyFilter:
    """Drop non-consented events and free-text/PII properties."""

    def __init__(
        self,
        allowed: frozenset[str] = DEFAULT_ALLOWED_PROPERTIES,
        *,
        salt: str = "flowforge",
    ) -> None:
        self._allowed = allowed
        self._salt = salt

    def apply(self, event: TelemetryEvent) -> TelemetryEvent | None:
        if not event.consent:
            return None
        safe: dict[str, Any] = {}
        for key, value in event.properties.items():
            if key not in self._allowed:
                continue
            if isinstance(value, bool) or isinstance(value, (int, float, str)):
                if isinstance(value, str) and len(value) > 64:
                    continue
                safe[key] = value
        session_hash = ""
        if event.session_id:
            digest = sha256((self._salt + event.session_id).encode("utf-8")).hexdigest()
            session_hash = digest[:16]
        return TelemetryEvent(
            name=event.name, properties=safe, consent=True,
            session_id=session_hash, occurred_at=event.occurred_at,
        )


Sink = Callable[[Sequence[TelemetryEvent]], Awaitable[None]]


class TelemetryCollector:
    """Buffer consented events and flush them to a host-provided sink."""

    def __init__(self, sink: Sink, *, privacy: PrivacyFilter | None = None, batch_size: int = 100) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._sink = sink
        self._privacy = privacy or PrivacyFilter()
        self._batch_size = batch_size
        self._pending: list[TelemetryEvent] = []

    async def record(self, event: TelemetryEvent) -> bool:
        safe = self._privacy.apply(event)
        if safe is None:
            return False
        self._pending.append(safe)
        if len(self._pending) >= self._batch_size:
            await self.flush()
        return True

    @property
    def pending(self) -> int:
        """Number of buffered events awaiting flush."""
        return len(self._pending)

    async def flush(self) -> int:
        if not self._pending:
            return 0
        batch = self._pending
        self._pending = []
        await self._sink(batch)
        return len(batch)


def funnel_counts(events: Sequence[TelemetryEvent], steps: Sequence[str]) -> list[dict[str, Any]]:
    """Count unique sessions reaching each ordered funnel step."""
    reached: dict[str, set[str]] = {step: set() for step in steps}
    for event in events:
        session = event.session_id
        if not session or event.name not in reached:
            continue
        reached[event.name].add(session)
    cumulative = set()
    result = []
    for step in steps:
        cumulative |= reached[step]
        result.append({"step": step, "sessions": len(reached[step]), "cumulative": len(cumulative)})
    return result


def heatmap_bins(
    events: Sequence[TelemetryEvent], *, columns: int = 10, rows: int = 10,
) -> dict[tuple[int, int], int]:
    """Coarsen pointer coordinates into grid bins (never store raw points)."""
    if columns < 1 or rows < 1:
        raise ValueError("grid dimensions must be positive")
    bins: Counter[tuple[int, int]] = Counter()
    for event in events:
        x = event.properties.get("grid_x")
        y = event.properties.get("grid_y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        bins[(int(x) % columns, int(y) % rows)] += 1
    return dict(bins)


class SusAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    answers: list[int] = Field(min_length=10, max_length=10)
    surface: str = Field(min_length=1, max_length=64)


def sus_score(answers: Sequence[int]) -> float:
    """Standard SUS score: odd items x-1, even items 5-x, summed x 2.5."""
    if len(answers) != 10 or any(not isinstance(a, int) or a < 1 or a > 5 for a in answers):
        raise ValueError("SUS needs ten integers from 1 to 5")
    total = sum((answer - 1) if index % 2 == 0 else (5 - answer)
                for index, answer in enumerate(answers))
    return round(total * 2.5, 2)


def sus_grade(score: float) -> str:
    if score >= 80.3:
        return "excellent"
    if score >= 68:
        return "good"
    if score >= 51:
        return "okay"
    return "poor"
