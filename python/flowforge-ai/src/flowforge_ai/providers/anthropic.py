"""Anthropic provider (M6 U6-2)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from flowforge.ports.ai import AiPermanentError, AiRequest, AiResult, AiTransientError, AiUsage


def _base_url() -> str:
    return os.environ.get("FLOWFORGE_AI_BASE_URL", "https://api.anthropic.com")


def _api_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "")


async def complete(request: AiRequest) -> AiResult:
    url = _base_url().rstrip("/") + "/v1/messages"
    headers = {
        "x-api-key": _api_key(),
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": request.model,
        "max_tokens": request.max_tokens,
        "system": request.system,
        "messages": [{"role": "user", "content": request.prompt}],
    }
    try:
        async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.TimeoutException as exc:
        raise AiTransientError(str(exc)) from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise AiTransientError(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        try:
            et = resp.json().get("error", {}).get("type", "")
        except Exception:
            et = ""
        raise AiPermanentError(et or f"HTTP {resp.status_code}")
    data = resp.json()
    text = ""
    for c in data.get("content", []):
        if c.get("type") == "text":
            text = c.get("text", "")
            break
    usage = data.get("usage", {})
    return AiResult(
        text=text,
        usage=AiUsage(input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0)),
        model=data.get("model", request.model),
    )
