"""U07: explicit embedding capability and OpenAI-compatible adapter."""

from __future__ import annotations

import pytest

from flowforge_jtbd.ports.llm import LlmCapability, VectorEmbeddingProvider, supports_capability
from flowforge_jtbd.ports.embedding_openai import OpenAiEmbeddingProvider
from flowforge_jtbd.ports.llm_claude import LlmProviderClaude
from flowforge_jtbd.ports.llm import LlmProviderError


class _Response:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


class _Client:
    def __init__(self, body, *, raises=False):
        self.body = body
        self.raises = raises
        self.calls = []

    async def post(self, url, *, json, headers):
        self.calls.append((url, json, headers))
        if self.raises:
            raise RuntimeError("transport")
        return _Response(self.body)


def test_capability_feature_test():
    claude = LlmProviderClaude(client=object())
    assert supports_capability(claude, LlmCapability.GENERATE) is True
    assert supports_capability(claude, LlmCapability.STREAM) is True
    assert supports_capability(claude, LlmCapability.EMBED) is False

    class Duck:
        def supports_capability(self, cap):
            return cap is LlmCapability.EMBED

        async def embed(self, text):
            return [1.0]

        def embedding_model_id(self):
            return "duck:v1"

    duck = Duck()
    assert supports_capability(duck, LlmCapability.EMBED) is True
    assert isinstance(duck, VectorEmbeddingProvider)
    assert duck.embedding_model_id() == "duck:v1"


async def test_openai_embed_success_and_validation(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = _Client({"data": [{"embedding": [0.1, 0.2]}]})
    provider = OpenAiEmbeddingProvider(api_key="test-key", client=client)
    assert provider.supports_capability(LlmCapability.EMBED) is True
    assert provider.embedding_model_id() == "openai:text-embedding-3-small"
    assert await provider.embed("claim text") == [0.1, 0.2]
    url, payload, headers = client.calls[0]
    assert url.endswith("/embeddings")
    assert payload["model"] == "text-embedding-3-small"
    assert headers["Authorization"] == "Bearer test-key"

    with pytest.raises(ValueError):
        OpenAiEmbeddingProvider(model="")
    with pytest.raises(LlmProviderError, match="non-empty"):
        await provider.embed("")
    with pytest.raises(LlmProviderError, match="not configured"):
        await OpenAiEmbeddingProvider(api_key=None, client=None).embed("x")


@pytest.mark.parametrize("body", [
    {},
    {"data": []},
    {"data": [{}]},
    {"data": [{"embedding": ["bad"]}]},
    {"data": [{"embedding": [float("nan")]}]},
])
async def test_openai_embed_rejects_bad_bodies(body):
    provider = OpenAiEmbeddingProvider(client=_Client(body))
    with pytest.raises(LlmProviderError, match="invalid embedding"):
        await provider.embed("x")


async def test_openai_embed_transport_error():
    provider = OpenAiEmbeddingProvider(client=_Client({}, raises=True))
    with pytest.raises(LlmProviderError, match="embedding request failed"):
        await provider.embed("x")


async def test_openai_embed_uses_httpx_when_no_client(monkeypatch):
    import httpx as _httpx

    captured = {}

    class _AsyncClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, *, json, headers):
            captured["url"] = url
            return _Response({"data": [{"embedding": [1.0]}]})

    monkeypatch.setattr(_httpx, "AsyncClient", _AsyncClient)
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    provider = OpenAiEmbeddingProvider()
    assert await provider.embed("x") == [1.0]
    assert captured["timeout"] == 30.0
    assert captured["url"].endswith("/embeddings")


def test_supports_capability_without_explicit_flag():
    class Duck:
        async def embed(self, text):
            return [1.0]

        def embedding_model_id(self):
            return "duck:v1"

    assert supports_capability(Duck(), LlmCapability.EMBED) is True
