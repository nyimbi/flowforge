"""OpenAI-compatible provider (M6 U6-2)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from flowforge.ports.ai import AiPermanentError, AiRequest, AiResult, AiTransientError, AiUsage


def _base_url() -> str:
    return os.environ.get("FLOWFORGE_AI_BASE_URL", "https://api.openai.com/v1")


def _api_key() -> str:
    return os.environ.get("FLOWFORGE_AI_API_KEY", "")


async def complete(request: AiRequest) -> AiResult:
    url = _base_url().rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {_api_key()}", "content-type": "application/json"}
    body = {
        "model": request.model,
        "max_tokens": request.max_tokens,
        "messages": [{"role": "system", "content": request.system}, {"role": "user", "content": request.prompt}],
    }
    try:
        async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.TimeoutException as exc:
        raise AiTransientError(str(exc)) from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise AiTransientError(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        raise AiPermanentError(f"HTTP {resp.status_code}")
    data = resp.json()
    choices = data.get("choices", [])
    text = choices[0].get("message", {}).get("content", "") if choices else ""
    usage = data.get("usage", {})
    return AiResult(
        text=text,
        usage=AiUsage(input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0)),
        model=data.get("model", request.model),
    )
