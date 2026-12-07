"""HTTP/SSE transport for MCP (U12).

Implements the same ``request/close`` protocol as the stdio transport so
``McpToolClient`` is transport-agnostic. JSON and text/event-stream responses
are both accepted.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .mcp import McpError


class StreamableHttpMcpTransport:
    def __init__(
        self,
        url: str,
        *,
        authorization_header: str | None = None,
        client: Any | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not url.startswith(("http://", "https://")):
            raise McpError("MCP http url must be http or https")
        self._url = url
        self._authorization = authorization_header
        self._client = client
        self._owns_client = client is None
        self._timeout = timeout_seconds
        self._request_id = 0
        self.notifications: list[dict[str, Any]] = []

    async def _client_instance(self) -> Any:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._request_id += 1
        message: dict[str, Any] = {
            "jsonrpc": "2.0", "id": self._request_id, "method": method,
        }
        if params is not None:
            message["params"] = params
        headers = {"Accept": "application/json, text/event-stream"}
        if self._authorization:
            headers["Authorization"] = self._authorization
        client = await self._client_instance()
        try:
            response = await client.post(self._url, json=message, headers=headers)
        except Exception as exc:  # noqa: BLE001 - transport errors are opaque
            raise McpError(f"MCP http transport failed: {exc}") from exc
        content_type = str(response.headers.get("content-type", ""))
        if "text/event-stream" in content_type:
            payload = self._parse_sse(response.text)
        else:
            try:
                payload = response.json()
            except Exception as exc:  # noqa: BLE001
                raise McpError("invalid MCP http response") from exc
        if not isinstance(payload, dict):
            raise McpError("invalid MCP http response")
        if "id" not in payload and str(payload.get("method", "")).startswith("notifications/"):
            self.notifications.append(payload)
            return {}
        if payload.get("id") != self._request_id:
            raise McpError("MCP response id mismatch")
        if "error" in payload:
            raise McpError(str(payload["error"].get("message", "MCP error")))
        return dict(payload.get("result", {}))

    @staticmethod
    def _parse_sse(text: str) -> dict[str, Any]:
        data = "\n".join(
            line[5:].strip()
            for line in text.splitlines()
            if line.startswith("data:")
        )
        if not data:
            raise McpError("empty MCP event stream")
        try:
            return json.loads(data)
        except ValueError as exc:
            raise McpError("invalid MCP event stream") from exc

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
