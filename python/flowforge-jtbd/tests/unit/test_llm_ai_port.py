"""AiPort -> LlmProvider adapter (U6-8)."""

from __future__ import annotations

import hashlib

import pytest

from flowforge.ports.ai import (
    AiPermanentError,
    AiRequest,
    AiResult,
    AiUsage,
    AiTransientError,
)
from flowforge_jtbd.ports import LlmProvider, LlmProviderError, LlmProviderFromAiPort


class _Ai:
    def __init__(self, response: str | Exception):
        self.response = response
        self.requests: list[AiRequest] = []

    async def complete(self, request: AiRequest) -> AiResult:
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return AiResult(
            text=self.response,
            usage=AiUsage(input_tokens=1, output_tokens=2),
            model=request.model,
        )


def test_adapter_satisfies_llm_provider_protocol():
    adapter = LlmProviderFromAiPort(_Ai("{}"), model="m")
    assert isinstance(adapter, LlmProvider)


async def test_generate_forwards_request_and_records_provenance():
    ai = _Ai('{"id":"x"}')
    adapter = LlmProviderFromAiPort(ai, model="m", timeout_seconds=42)
    text = await adapter.generate("prompt", max_tokens=123, temperature=0.4, system="sys")
    assert text == '{"id":"x"}'
    req = ai.requests[0]
    assert req.model == "m" and req.system == "sys"
    assert req.max_tokens == 123 and req.timeout_seconds == 42
    assert adapter.last_result is not None and adapter.last_result.model == "m"
    assert adapter.last_prompt_sha256 == hashlib.sha256(b"prompt").hexdigest()


async def test_generate_defaults_system_to_empty_string():
    ai = _Ai("ok")
    await LlmProviderFromAiPort(ai, model="m").generate("prompt")
    assert ai.requests[0].system == ""


async def test_transient_error_maps_to_llm_provider_error():
    ai = _Ai(AiTransientError("429"))
    with pytest.raises(LlmProviderError, match="transient"):
        await LlmProviderFromAiPort(ai, model="m").generate("prompt")


async def test_permanent_error_maps_to_llm_provider_error():
    ai = _Ai(AiPermanentError("401"))
    with pytest.raises(LlmProviderError, match="permanent"):
        await LlmProviderFromAiPort(ai, model="m").generate("prompt")


async def test_unsupported_capabilities_are_explicit():
    adapter = LlmProviderFromAiPort(_Ai("ok"), model="m")
    with pytest.raises(NotImplementedError, match="embedding"):
        await adapter.embed("text")
    with pytest.raises(NotImplementedError, match="streaming"):
        adapter.stream_chat([{"role": "user", "content": "hi"}])


@pytest.mark.parametrize("model,timeout", [("", 60), ("m", 0)])
def test_constructor_rejects_invalid_config(model, timeout):
    with pytest.raises(ValueError):
        LlmProviderFromAiPort(_Ai("ok"), model=model, timeout_seconds=timeout)


@pytest.mark.parametrize("prompt,max_tokens", [("", 10), ("p", 0)])
async def test_generate_rejects_invalid_args(prompt, max_tokens):
    with pytest.raises(ValueError):
        await LlmProviderFromAiPort(_Ai("ok"), model="m").generate(
            prompt, max_tokens=max_tokens
        )
