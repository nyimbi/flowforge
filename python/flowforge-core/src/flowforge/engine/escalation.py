"""Pure escalation ladder planning (M1, U1-4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from flowforge.dsl.workflow_def import Escalation, EscalationAction


@dataclass(frozen=True)
class EscalationRunRecord:
	escalation_id: str
	run_no: int
	fired_at: datetime


@dataclass(frozen=True)
class PlannedRun:
	escalation_id: str
	run_no: int
	actions: list[EscalationAction] = field(default_factory=list)


def plan_escalations(
	escalations,
	*,
	trigger_kind,
	breach_due_at,
	now,
	runs,
):
	out: list[PlannedRun] = []
	# prior runs by escalation_id
	last_by: dict[str, EscalationRunRecord] = {}
	for r in runs:
		if r.escalation_id not in last_by or r.fired_at > last_by[r.escalation_id].fired_at:
			last_by[r.escalation_id] = r
	for esc in sorted(escalations, key=lambda e: e.level):
		if trigger_kind != "manual" and esc.trigger.kind != trigger_kind:
			continue
		if trigger_kind == "manual":
			last = last_by.get(f"esc-{esc.level}")
			run_no = last.run_no + 1 if last is not None else 1
			out.append(PlannedRun(
				escalation_id=f"esc-{esc.level}", run_no=run_no,
				actions=list(esc.actions),
			))
			continue
		due_at = breach_due_at + timedelta(seconds=esc.after_seconds)
		if now < due_at:
			continue
		last = last_by.get(f"esc-{esc.level}")
		if last is None:
			out.append(PlannedRun(escalation_id=f"esc-{esc.level}", run_no=1, actions=list(esc.actions)))
		else:
			if not esc.repeat:
				continue
			if (now - last.fired_at).total_seconds() < esc.cooldown_seconds:
				continue
			out.append(PlannedRun(escalation_id=f"esc-{esc.level}", run_no=last.run_no + 1, actions=list(esc.actions)))
	# Ladder semantics: when multiple levels are due, fire only the highest one.
	if len(out) > 1:
		max_after = max(e.after_seconds for e in escalations if e.trigger.kind == trigger_kind and any(p.escalation_id == f"esc-{e.level}" for p in out))
		out = [p for p in out if any(e.level == int(p.escalation_id.split("-")[1]) and e.after_seconds == max_after for e in escalations)]
	return out
