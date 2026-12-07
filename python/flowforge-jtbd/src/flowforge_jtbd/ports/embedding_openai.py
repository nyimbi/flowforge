"""OpenAI-compatible embedding provider (U07).

Injected HTTP clients keep tests offline; production uses an API key from
the environment and never writes it to logs or metadata.
"""

from __future__ import annotations

import math
import os
from typing import Any

import httpx

from .llm import LlmCapability, LlmProviderError


class OpenAiEmbeddingProvider:
    """Embed text with an OpenAI-compatible embeddings endpoint."""

    def __init__(
        self,
        *,
        model: str = "text-embedding-3-small",
        api_key: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        client: Any | None = None,
    ) -> None:
        if not model:
            raise ValueError("model must be a non-empty string")
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._client = client
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")

    def supports_capability(self, capability: LlmCapability) -> bool:
        return capability is LlmCapability.EMBED

    def embedding_model_id(self) -> str:
        return f"openai:{self._model}"

    async def embed(self, text: str) -> list[float]:
        if not text:
            raise LlmProviderError("embedding input must be non-empty")
        if self._client is None and not self._api_key:
            raise LlmProviderError("OPENAI_API_KEY is not configured")
        payload = {"model": self._model, "input": text}
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            if self._client is not None:
                response = await self._client.post(
                    f"{self._base_url}/embeddings", json=payload, headers=headers,
                )
            else:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    response = await client.post(
                        f"{self._base_url}/embeddings", json=payload, headers=headers,
                    )
            body = response.json()
        except Exception as exc:  # noqa: BLE001 - provider errors are opaque
            raise LlmProviderError(f"embedding request failed: {exc}") from exc
        vectors = body.get("data") if isinstance(body, dict) else None
        if not isinstance(vectors, list) or not vectors:
            raise LlmProviderError("invalid embedding response")
        values = vectors[0].get("embedding") if isinstance(vectors[0], dict) else None
        if not isinstance(values, list) or not values:
            raise LlmProviderError("invalid embedding")
        try:
            vector = [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise LlmProviderError("invalid embedding") from exc
        if not all(math.isfinite(value) for value in vector):
            raise LlmProviderError("invalid embedding")
        return vector
