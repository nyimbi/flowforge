"""Escalation execution service (M1 U1-8)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from flowforge.engine.escalation import plan_escalations
from flowforge_sqlalchemy.schedule_models import WorkflowEscalationRun
from flowforge.ids import new_id

logger = logging.getLogger(__name__)


class SchedulerService:
    def __init__(self, session_factory: Any, outbox: Any = None):
        self._sf = session_factory
        self._outbox = outbox

    async def run_escalations(self, *, instance_id: str, state: str, seq: int, trigger_kind: str, breach_due_at: datetime, now: datetime, escalations: list, tenant_id: str, escalation_id: str | None = None) -> int:
        """Plan due escalations, record runs before emitting actions (S-20), and emit envelopes."""
        async with self._sf() as s:
            # Load prior runs
            from sqlalchemy import select
            res = await s.execute(
                select(WorkflowEscalationRun).where(
                    WorkflowEscalationRun.instance_id == instance_id,
                    WorkflowEscalationRun.state == state,
                    WorkflowEscalationRun.seq == seq,
                )
            )
            from datetime import timezone as _tz
            prior = []
            for r in res.scalars().all():
                fired = r.fired_at
                if fired is not None and fired.tzinfo is None:  # pragma: no branch
                    fired = fired.replace(tzinfo=_tz.utc)
                prior.append(__import__("flowforge.engine.escalation", fromlist=["EscalationRunRecord"]).EscalationRunRecord(
                    escalation_id=r.escalation_id, run_no=r.run_no, fired_at=fired,
                ))
            selected = [
                e for e in escalations
                if escalation_id is None or f"esc-{e.level}" == escalation_id
            ]
            planned = plan_escalations(
                selected,
                trigger_kind=trigger_kind,
                breach_due_at=breach_due_at,
                now=now,
                runs=prior,
            )
            # Record runs first, commit
            for p in planned:
                s.add(WorkflowEscalationRun(
                    id=new_id(), tenant_id=tenant_id, instance_id=instance_id,
                    state=state, seq=seq, escalation_id=p.escalation_id,
                    run_no=p.run_no, fired_at=now,
                ))
            await s.commit()

        # Emit envelopes
        if self._outbox is not None:
            for p in planned:
                for idx, action in enumerate(p.actions):
                    kind = action.kind
                    body = {
                        "instance_id": instance_id,
                        "tenant_id": tenant_id,
                        "state": state,
                        "seq": seq,
                        "escalation_id": p.escalation_id,
                        "run_no": p.run_no,
                        "kind": kind,
                    }
                    if kind == "fire_event":
                        body["template"] = action.template
                    else:
                        body["template"] = action.template
                    await self._outbox.dispatch(__import__("flowforge.ports.types", fromlist=["OutboxEnvelope"]).OutboxEnvelope(
                        kind="wf.escalation.action",
                        tenant_id=tenant_id,
                        body=body,
                        correlation_id=instance_id,
                        dedupe_key=f"esc:{instance_id}:{seq}:{p.escalation_id}:{p.run_no}:{idx}",
                    ))
        return len(planned)
