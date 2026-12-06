"""AI call worker with refusal ladder (M7 U7-4/U7-7)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from flowforge.ports.ai import AiPermanentError, AiRequest, AiTransientError

logger = logging.getLogger(__name__)


def tenant_key(tenant_id: str, name: str) -> str:
    return f"flowforge.ai.{name}:{tenant_id}"


def render_prompt(
    template: str, values: dict[str, Any], redact_paths: tuple[str, ...] | list[str] = (),
) -> str:
    """Render placeholders, masking values listed in ``ai.redact_paths``."""
    out = template
    redacted = set(redact_paths or ())
    for k, v in values.items():
        masked = k in redacted or any(
            path.removeprefix("context.") == k for path in redacted
        )
        out = out.replace("{{" + k + "}}", "[REDACTED]" if masked else str(v))
    return out


async def handle_ai_call(envelope, *, ai, settings, metrics=None, db=None, instances=None, now=None):
    """Process one wf.ai.call envelope, applying the governance ladder."""
    body = getattr(envelope, "body", {}) or {}
    _started = datetime.now(timezone.utc)
    tenant_id = body.get("tenant_id", "default")
    model = body.get("model", "")

    async def setting(name, default):
        try:
            value = await settings.get(tenant_key(tenant_id, name))
            return default if value is None else value
        except Exception:
            return default

    async def refuse(reason):
        if db is not None:
            try:
                await db.record_refusal(body, reason)
            except Exception as exc:  # pragma: no cover
                logger.debug("refusal record failed: %s", exc)
        if metrics is not None:
            try:
                metrics.emit("flowforge_ai_calls_total", 1.0, {"status": "refused", "reason": reason})
            except Exception as exc:  # pragma: no cover
                logger.debug("metric emit failed: %s", exc)
        return {"status": "refused", "reason": reason}

    if not await setting("enabled", False):
        return await refuse("disabled")
    allow_list = await setting("model_allow_list", ["claude-sonnet-5-5"])
    if model not in allow_list:
        return await refuse("model_not_allowed")

    redact_paths = await setting("redact_paths", [])
    if db is not None and hasattr(db, "begin_call"):
        if not await db.begin_call(body):
            return {"status": "duplicate", "duplicate": True}
    prompt = render_prompt(
        body.get("prompt_template", ""), body.get("values") or {},
        redact_paths if isinstance(redact_paths, (list, tuple)) else [],
    )
    pricing = await setting("pricing", {})
    price = pricing.get(model) if isinstance(pricing, dict) else None
    if not price:
        return await refuse("unpriced_model")
    estimate = (len(prompt) // 4 + 1) * float(price.get("input_per_mtok", 0)) / 1_000_000
    estimate += int(body.get("max_tokens", 0)) * float(price.get("output_per_mtok", 0)) / 1_000_000
    cap = float(body.get("max_cost_usd", 0) or 0)
    if cap and estimate > cap:
        return await refuse("cost_cap")
    budget = float(await setting("budget_usd_month", 0) or 0)
    spent = 0.0
    if db is not None:
        try:
            spent = float(await db.spent_this_month(tenant_id))
        except Exception as exc:  # pragma: no cover
            logger.debug("spent query failed: %s", exc)
    if spent + estimate > budget:
        return await refuse("budget")

    attempts = 0
    last_exc = None
    for attempt in range(int(body.get("retries", 0) or 0) + 1):
        attempts = attempt + 1
        try:
            result = await ai.complete(AiRequest(
                model=model, system=body.get("system", "assistant"), prompt=prompt,
                max_tokens=int(body.get("max_tokens", 4096)),
                timeout_seconds=int(body.get("timeout_seconds", 60)),
            ))
        except AiTransientError as exc:
            last_exc = exc
            continue
        except AiPermanentError:
            return await refuse("provider_error")
        text = result.text.strip()
        try:
            output = json.loads(text)
        except json.JSONDecodeError:
            return await refuse("schema_mismatch")
        # The success row is written through finish_call below so the call
        # row and its event share one transaction (G-03).
        if metrics is not None:
            try:
                if hasattr(metrics, "record_histogram"):
                    metrics.record_histogram(
                        "flowforge_ai_latency_seconds",
                        (datetime.now(timezone.utc) - _started).total_seconds(),
                        {"model": model},
                    )
            except Exception as exc:  # pragma: no cover
                logger.debug("latency metric failed: %s", exc)
        if metrics is not None:
            try:
                metrics.emit("flowforge_ai_calls_total", 1.0, {"status": "succeeded", "reason": ""})
            except Exception as exc:  # pragma: no cover
                logger.debug("metric emit failed: %s", exc)
        sha = hashlib.sha256(prompt.encode()).hexdigest()
        event_kind = "wf.human_task.create" if body.get("review") else "wf.ai.result"
        # Record the call and fire the event in one transaction (G-03). If the
        # adapter supports finish_call it owns both writes; otherwise fall back
        # to separate calls.
        if db is not None and hasattr(db, "finish_call"):
            await db.finish_call(body, output, sha, result, attempts, event_kind)
            return {"status": "awaiting_review" if body.get("review") else "succeeded",
                    "output": output, "attempts": attempts, "prompt_sha256": sha,
                    "event": event_kind}
        if body.get("review"):
            if db is not None:
                try:
                    await db.emit_human_task(body, output)
                except Exception as exc:  # pragma: no cover
                    logger.debug("review task emit failed: %s", exc)
            return {"status": "awaiting_review", "output": output, "attempts": attempts,
                    "prompt_sha256": sha}
        return {"status": "succeeded", "output": output, "attempts": attempts,
                "prompt_sha256": sha}
    return await refuse(f"provider_error:{last_exc}")
