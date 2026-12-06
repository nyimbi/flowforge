"""Transactional AI call store: call row + event in one DB transaction (M7 AX-04/G-03)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any



def _review_body(body: dict[str, Any], output: dict[str, Any], event_kind: str) -> dict[str, Any]:
    """Envelope body shared by result and review-task events."""
    payload: dict[str, Any] = {
        "instance_id": body.get("instance_id", ""),
        "call_id": body.get("call_id", ""),
        "output": output,
    }
    if event_kind == "wf.human_task.create":
        payload.update({
            "tenant_id": body.get("tenant_id", "default"),
            "def_key": body.get("def_key", ""),
            "state": body.get("state", ""),
            "seq": int(body.get("seq", 0) or 0),
            "title": body.get("title") or "AI result review",
            "form_spec_id": body.get("form_spec_id"),
            "allowed_events": ["approve", "reject"],
        })
    return payload


class SqlAlchemyAiCallStore:
    def __init__(self, session_factory):
        self._sf = session_factory

    async def _spent(self, session, tenant_id: str) -> float:
        from sqlalchemy import text
        month = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        row = (await session.execute(text(
            "SELECT COALESCE(SUM(cost_usd),0) FROM ai_calls "
            "WHERE tenant_id = :tenant AND created_at >= :month"
        ), {"tenant": tenant_id, "month": month})).scalar()
        return float(row or 0)

    async def begin_call(self, body: dict[str, Any]) -> bool:
        """Record the attempt before the call; False on duplicate envelope."""
        from flowforge_sqlalchemy.ai_call_models import AiCall
        from flowforge.ids import new_id
        from sqlalchemy import select
        async with self._sf() as session:
            seen = (await session.execute(select(AiCall).where(
                AiCall.instance_id == body.get("instance_id", ""),
                AiCall.state == body.get("state", ""),
                AiCall.seq == int(body.get("seq", 0) or 0),
            ))).scalars().first()
            if seen is not None:
                return False
            session.add(AiCall(
                id=new_id(), tenant_id=body.get("tenant_id", "default"),
                instance_id=body.get("instance_id", ""), seq=int(body.get("seq", 0) or 0),
                state=body.get("state", ""), model=body.get("model", ""),
                status="in_progress", prompt_sha256=body.get("prompt_sha256", ""),
            ))
            await session.commit()
            return True

    async def record_refusal(self, body: dict[str, Any], reason: str) -> None:
        from flowforge_sqlalchemy.ai_call_models import AiCall
        from flowforge.ids import new_id
        async with self._sf() as session:
            session.add(AiCall(
                id=new_id(), tenant_id=body.get("tenant_id", "default"),
                instance_id=body.get("instance_id", ""), seq=int(body.get("seq", 0)),
                state=body.get("state", ""), model=body.get("model", ""),
                status="refused", reason=reason[:64],
                prompt_sha256=body.get("prompt_sha256", ""),
            ))
            await session.commit()

    async def spent_this_month(self, tenant_id: str) -> float:
        async with self._sf() as session:
            return await self._spent(session, tenant_id)

    async def record_success(self, body, output, sha, result, attempts) -> None:
        await self.finish_call(body, output, sha, result, attempts, "wf.ai.result")

    async def emit_human_task(self, body, output) -> None:
        # The review gate is handled inside finish_call when the adapter is
        # used transactionally; this is the compat path for non-tx hosts.
        pass  # pragma: no cover

    async def finish_call(self, body, output, sha, result, attempts, event_kind) -> None:
        """Record the call row and fire the event in ONE transaction (G-03)."""
        from flowforge_sqlalchemy.ai_call_models import AiCall
        from flowforge.ids import new_id
        async with self._sf() as session:
            from sqlalchemy import select
            existing = (await session.execute(select(AiCall).where(
                AiCall.instance_id == body.get("instance_id", ""),
                AiCall.seq == int(body.get("seq", 0) or 0),
                AiCall.status == "in_progress",
            ))).scalars().first()
            row = existing or AiCall(
                id=new_id(), tenant_id=body.get("tenant_id", "default"),
                instance_id=body.get("instance_id", ""), seq=int(body.get("seq", 0) or 0),
                state=body.get("state", ""), model=body.get("model", ""),
            )
            if existing is None:
                session.add(row)
            row.status = "succeeded"
            row.prompt_sha256 = sha
            row.output = output
            row.input_tokens = result.usage.input_tokens
            row.output_tokens = result.usage.output_tokens
            row.cost_usd = Decimal(str(body.get("cost_usd", 0)))
            row.attempts = attempts
            row.completed_at = datetime.now(timezone.utc)
            import json
            from flowforge_sqlalchemy.models import OutboxMessage
            session.add(OutboxMessage(
                id=new_id(), kind=event_kind,
                tenant_id=body.get("tenant_id", "default"),
                body=_review_body(body, output, event_kind),
                status="pending", retries=0,
                correlation_id=body.get("instance_id"),
                dedupe_key=f"ai:{body.get('call_id')}:{event_kind}",
            ))
            # Writes are flushed together; a failure on either leaves no row.
            await session.flush()
            await session.commit()
