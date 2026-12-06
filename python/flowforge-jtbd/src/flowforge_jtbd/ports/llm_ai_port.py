"""Adapt the core :class:`AiPort` to the JTBD :class:`LlmProvider` port.

Per U6-8, ``flowforge jtbd ai-draft`` must run the real
:class:`~flowforge_jtbd.ai.nl_to_jtbd.NlToJtbdGenerator` through the
host-wired ``AiPort`` rather than a bespoke draft helper. The generator
only needs single-shot text generation, so this adapter maps
``AiPort.complete(AiRequest)`` onto ``LlmProvider.generate`` and leaves
the two unused capabilities explicit: they raise ``NotImplementedError``
instead of silently returning junk.

The adapter records the last ``AiResult`` and the SHA-256 of the last
prompt so callers can attach trustworthy provenance to the written spec.
"""

from __future__ import annotations

import hashlib
from typing import AsyncIterator

from flowforge.ports.ai import (
    AiPermanentError,
    AiRequest,
    AiPort,
    AiResult,
    AiTransientError,
)

from .llm import LlmProviderError


class LlmProviderFromAiPort:
    """Route JTBD generation through a core :class:`AiPort`.

    Parameters
    ----------
    ai:
        The host-wired ``AiPort`` (Anthropic, OpenAI-compatible, etc.).
    model:
        Model id placed on every :class:`AiRequest`.
    timeout_seconds:
        Per-call timeout forwarded to the port.
    """

    def __init__(self, ai: AiPort, *, model: str, timeout_seconds: int = 60) -> None:
        if not model:
            raise ValueError("model must be a non-empty string")
        if timeout_seconds < 1:
            raise ValueError("timeout_seconds must be >= 1")
        self._ai = ai
        self._model = model
        self._timeout_seconds = timeout_seconds
        self.last_result: AiResult | None = None
        self.last_prompt_sha256: str = ""

    async def generate(
        self,
        prompt: str,
        *,
        max_tokens: int = 4000,
        temperature: float = 0.2,
        system: str | None = None,
    ) -> str:
        if not prompt:
            raise ValueError("prompt must be non-empty")
        if max_tokens < 1:
            raise ValueError("max_tokens must be >= 1")
        request = AiRequest(
            model=self._model,
            system=system or "",
            prompt=prompt,
            max_tokens=max_tokens,
            timeout_seconds=self._timeout_seconds,
        )
        try:
            result = await self._ai.complete(request)
        except AiTransientError as exc:
            raise LlmProviderError(f"AiPort transient failure: {exc}") from exc
        except AiPermanentError as exc:
            raise LlmProviderError(f"AiPort permanent failure: {exc}") from exc
        self.last_result = result
        self.last_prompt_sha256 = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        return result.text

    async def embed(self, text: str) -> list[float]:
        raise NotImplementedError("AiPort does not expose an embedding capability")

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4000,
    ) -> AsyncIterator[str]:
        raise NotImplementedError("AiPort does not expose a streaming capability")


__all__ = ["LlmProviderFromAiPort"]
