"""Draft service (M6 U6-4)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from flowforge.ports.ai import AiPermanentError, AiRequest, AiPort, AiTransientError
from flowforge_ai.prompt import PROMPT_SHA256, render


@dataclass(frozen=True)
class DraftOutcome:
    proposal: dict[str, Any] | None
    model: str
    prompt_sha256: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _parse_json(text: str) -> dict | None:
    text = text.strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        if "```" not in text:
            return None
        for part in text.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            try:
                parsed = json.loads(part)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
        return None


async def draft_workflow(description: str, *, ai: AiPort, model: str, max_tokens: int = 4096, timeout_seconds: int = 60) -> DraftOutcome:
    prompt = render(description)
    system = "Return one JSON object and nothing else."
    req = AiRequest(model=model, system=system, prompt=prompt, max_tokens=max_tokens, timeout_seconds=timeout_seconds)
    try:
        result = await ai.complete(req)
    except AiTransientError as e:
        await asyncio.sleep(2)
        try:
            result = await ai.complete(req)
        except AiTransientError as e2:
            return DraftOutcome(proposal=None, model=model, prompt_sha256=PROMPT_SHA256, errors=[str(e2)])
        except AiPermanentError as e2:
            return DraftOutcome(proposal=None, model=model, prompt_sha256=PROMPT_SHA256, errors=[str(e2)])
    except AiPermanentError as e:
        return DraftOutcome(proposal=None, model=model, prompt_sha256=PROMPT_SHA256, errors=[str(e)])
    # One validated retry when the model returns unparseable JSON.
    proposal = _parse_json(result.text)
    if proposal is None:
        try:
            result = await ai.complete(req)
        except (AiTransientError, AiPermanentError) as exc:
            return DraftOutcome(
                proposal=None, model=model, prompt_sha256=PROMPT_SHA256,
                errors=[f"invalid json: {exc}"],
            )
        proposal = _parse_json(result.text)
    if proposal is None:
        return DraftOutcome(
            proposal=None, model=model, prompt_sha256=PROMPT_SHA256,
            errors=["invalid json"],
        )
    return DraftOutcome(proposal=proposal, model=result.model, prompt_sha256=PROMPT_SHA256, errors=[])
