"""Generic outbound HTTP webhook connector."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .base import ConnectorBase, ConnectorResult, PayloadInput
from .http_policy import HTTPRequestPolicy, send_with_policy
from .payloads import HTTPWebhookPayload

_log = logging.getLogger(__name__)


class HTTPWebhookConnector(ConnectorBase):
	"""Send a JSON POST to a configurable URL.

	Args:
		url: Target URL.
		headers: Extra headers to include (e.g. Authorization).
		timeout: Request timeout in seconds.
	"""

	connector_id = "http_webhook"
	payload_models = {"post_json": HTTPWebhookPayload}

	def __init__(
		self,
		url: str,
		*,
		headers: dict[str, str] | None = None,
		timeout: float = 30.0,
		policy: HTTPRequestPolicy | None = None,
	) -> None:
		if not url:
			raise ValueError("HTTPWebhookConnector requires a URL")
		self._url = url
		self._headers = headers or {}
		self._timeout = timeout
		self._policy = policy

	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		try:
			model = HTTPWebhookPayload.from_payload(payload)
			async with httpx.AsyncClient(timeout=self._timeout) as client:
				r = await send_with_policy(
					connector_id=self.connector_id,
					policy=self._policy,
					send=lambda: client.post(
						self._url,
						json=model.to_payload(),
						headers=self._headers,
					),
				)
			if r.is_success:
				try:
					data = r.json()
				except Exception:
					data = {"body": r.text}
				return ConnectorResult(ok=True, data=data, status_code=r.status_code)
			return ConnectorResult(
				ok=False,
				error=f"HTTP {r.status_code}: {r.text[:200]}",
				status_code=r.status_code,
			)
		except Exception as exc:
			_log.error("HTTPWebhookConnector.execute failed: %s", exc)
			return ConnectorResult(ok=False, error=str(exc))
