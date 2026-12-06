"""Outbox handler for wf.ai.call (M7). Records the AI call result."""

from __future__ import annotations

import logging
from typing import Any

from flowforge_sqlalchemy.ai_call_models import AiCall

logger = logging.getLogger(__name__)


def make_ai_call_handler(*, session_factory: Any = None, ai_port: Any = None):
    async def _handler(env):
        body = getattr(env, "body", {}) or {}
        if session_factory is None:
            logger.debug("ai.call (no-op): %s", body)
            return None
        import uuid6
        from flowforge.ports.ai import AiRequest
        rid = str(uuid6.uuid7())
        model = body.get("model", "claude-sonnet-5-5")
        prompt = body.get("prompt", "")
        async with session_factory() as s:
            call = AiCall(id=rid, tenant_id=body.get("tenant_id", "default"), instance_id=body.get("instance_id"), model=model, prompt_sha256=__import__("hashlib").sha256(prompt.encode()).hexdigest(), output_text="", status="refused")
            s.add(call)
            await s.commit()
        if ai_port is not None:
            try:
                res = await ai_port.complete(AiRequest(model=model, system="assistant", prompt=prompt, max_tokens=4096, timeout_seconds=60))
                async with session_factory() as s:
                    row = await s.get(AiCall, rid)
                    if row is not None:  # pragma: no branch
                        row.output_text = res.text
                        row.input_tokens = res.usage.input_tokens
                        row.output_tokens = res.usage.output_tokens
                        row.status = "succeeded"
                        await s.commit()
            except Exception as exc:  # pragma: no cover
                async with session_factory() as s:
                    row = await s.get(AiCall, rid)
                    if row is not None:
                        row.status = "failed"
                        row.error = str(exc)
                        await s.commit()
        return None

    return _handler
