"""Pause-aware timers.

A timer is a tuple ``(instance_id, event, fire_at)``. The simulator uses
:func:`elapsed_seconds` to compute SLA percentages; production hosts wire
this to the existing scheduler infrastructure.
"""

from __future__ import annotations

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
	from ..dsl.workflow_def import State, WorkflowDef
	from .fire import FireResult, Instance

TIMER_KEY = "__timer__"
TIMER_ELAPSED_EVENT = "timer_elapsed"


def elapsed_seconds(started_at: datetime, now: datetime | None = None) -> int:
	now = now or datetime.now(timezone.utc)
	return int((now - started_at).total_seconds())


def sla_percent(started_at: datetime, breach_seconds: int, now: datetime | None = None) -> int:
	if breach_seconds <= 0:
		return 0
	pct = int((elapsed_seconds(started_at, now) / breach_seconds) * 100)
	return max(0, min(pct, 100))


def fire_at(started_at: datetime, breach_seconds: int) -> datetime:
	return started_at + timedelta(seconds=breach_seconds)


def begin_timer(instance: Instance, state_def: State, *, now: datetime | None = None) -> dict[str, Any]:
	"""Record the deadline for a ``timer`` state in ``instance.context``.

	The deadline is stored as ISO 8601 so a replayed or reloaded instance
	sees the original deadline, not one recomputed from the current clock.
	"""
	now = now or datetime.now(timezone.utc)
	record = {
		"state": state_def.name,
		"fire_at": fire_at(now, state_def.timer_seconds or 0).isoformat(),
	}
	instance.context[TIMER_KEY] = record
	instance.history.append(f"timer:entered:{state_def.name}:fire_at:{record['fire_at']}")
	return record


def timer_due(instance: Instance, *, now: datetime | None = None) -> bool:
	"""True when the instance sits in the timer state whose deadline has passed."""
	now = now or datetime.now(timezone.utc)
	raw = instance.context.get(TIMER_KEY)
	if not raw or raw.get("state") != instance.state:
		return False
	return now >= datetime.fromisoformat(raw["fire_at"])


@dataclass(frozen=True)
class TimerCandidate:
	"""An instance the host loaded from storage, with its definition."""

	wd: WorkflowDef
	instance: Instance


@dataclass(frozen=True)
class TimerResult:
	instance_id: str
	state: str
	fired: bool
	fire_result: FireResult | None = None
	error: str | None = None


class TimerScheduler:
	"""Fire ``timer_elapsed`` on every candidate whose deadline has passed.

	The host runs this on its own schedule (cron, worker loop). Instances
	that are not due are skipped without touching them.
	"""

	async def check_timers(
		self,
		candidates: list[TimerCandidate],
		*,
		now: datetime | None = None,
		tenant_id: str = "default",
		principal: Any = None,
		dispatch_ports: bool = True,
	) -> list[TimerResult]:
		from .request import FireRequest, fire_request

		now = now or datetime.now(timezone.utc)
		results: list[TimerResult] = []
		for cand in candidates:
			if not timer_due(cand.instance, now=now):
				continue
			try:
				result = await fire_request(
					cand.wd,
					cand.instance,
					FireRequest(
						event=TIMER_ELAPSED_EVENT,
						tenant_id=tenant_id,
						idempotency_key=f"timer:{cand.instance.id}:{cand.instance.seq}",
						principal=principal,
					),
					dispatch_ports=dispatch_ports,
				)
				results.append(TimerResult(cand.instance.id, cand.instance.state, True, result))
			except Exception as exc:
				results.append(TimerResult(cand.instance.id, cand.instance.state, False, error=str(exc)))
		return results
