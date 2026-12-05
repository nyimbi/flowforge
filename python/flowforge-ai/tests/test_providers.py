from __future__ import annotations

import os

import pytest
from pytest_httpserver import HTTPServer

from flowforge.ports.ai import AiRequest
from flowforge_ai.providers import anthropic, openai_compatible


@pytest.mark.asyncio
async def test_anthropic_ok(httpserver: HTTPServer):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    os.environ["ANTHROPIC_API_KEY"] = "k"
    httpserver.expect_request("/v1/messages").respond_with_json({"content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 3, "output_tokens": 4}, "model": "m"})
    r = await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))
    assert r.text == "hi"
    assert r.usage.input_tokens == 3


@pytest.mark.asyncio
async def test_anthropic_429_transient(httpserver: HTTPServer):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/v1/messages").respond_with_data(status=429)
    with pytest.raises(Exception):
        await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))


@pytest.mark.asyncio
async def test_openai_ok(httpserver: HTTPServer):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    os.environ["FLOWFORGE_AI_API_KEY"] = "k"
    httpserver.expect_request("/chat/completions").respond_with_json({"choices": [{"message": {"content": "yo"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 2}, "model": "m"})
    r = await openai_compatible.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))
    assert r.text == "yo"


@pytest.mark.asyncio
async def test_anthropic_400_permanent(httpserver):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/v1/messages").respond_with_json({"error": {"type": "invalid_request_error"}}, status=400)
    from flowforge.ports.ai import AiPermanentError
    with pytest.raises(AiPermanentError, match="invalid_request_error"):
        await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))


@pytest.mark.asyncio
async def test_openai_500_transient(httpserver):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/chat/completions").respond_with_data(status=500)
    from flowforge.ports.ai import AiTransientError
    with pytest.raises(AiTransientError):
        await openai_compatible.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))


@pytest.mark.asyncio
async def test_openai_400_permanent(httpserver):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/chat/completions").respond_with_data(status=400)
    from flowforge.ports.ai import AiPermanentError
    with pytest.raises(AiPermanentError):
        await openai_compatible.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))


@pytest.mark.asyncio
async def test_anthropic_timeout(monkeypatch):
    import httpx
    async def fail(*a, **k):
        raise httpx.TimeoutException("timeout")
    monkeypatch.setattr(httpx.AsyncClient, "post", fail)
    os.environ["FLOWFORGE_AI_BASE_URL"] = "http://localhost:1"
    from flowforge.ports.ai import AiTransientError
    with pytest.raises(AiTransientError):
        await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=1))


@pytest.mark.asyncio
async def test_anthropic_no_text_content(httpserver):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/v1/messages").respond_with_json({"content": [{"type": "tool_use"}], "usage": {}})
    r = await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))
    assert r.text == ""


@pytest.mark.asyncio
async def test_anthropic_bad_error_json(httpserver):
    os.environ["FLOWFORGE_AI_BASE_URL"] = httpserver.url_for("").rstrip("/")
    httpserver.expect_request("/v1/messages").respond_with_data("not json", status=400, content_type="application/json")
    from flowforge.ports.ai import AiPermanentError
    with pytest.raises(AiPermanentError):
        await anthropic.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=5))


@pytest.mark.asyncio
async def test_openai_timeout(monkeypatch):
    import httpx
    async def fail(*a, **k):
        raise httpx.TimeoutException("timeout")
    monkeypatch.setattr(httpx.AsyncClient, "post", fail)
    os.environ["FLOWFORGE_AI_BASE_URL"] = "http://localhost:1"
    from flowforge.ports.ai import AiTransientError
    with pytest.raises(AiTransientError):
        await openai_compatible.complete(AiRequest(model="m", system="s", prompt="p", max_tokens=10, timeout_seconds=1))
