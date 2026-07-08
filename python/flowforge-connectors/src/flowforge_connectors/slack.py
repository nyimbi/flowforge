"""Slack Incoming Webhook connector."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .base import ConnectorBase, ConnectorResult, PayloadInput
from .http_policy import HTTPRequestPolicy, send_with_policy
from .payloads import PayloadValidationError, SlackMessagePayload

_log = logging.getLogger(__name__)


class SlackConnector(ConnectorBase):
	"""Post a message to a Slack channel via Incoming Webhook URL."""

	connector_id = "slack"
	payload_models = {"post_message": SlackMessagePayload}

	def __init__(self, webhook_url: str, *, policy: HTTPRequestPolicy | None = None) -> None:
		if not webhook_url:
			raise ValueError("SlackConnector requires a webhook_url")
		self._url = webhook_url
		self._policy = policy

	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		try:
			model = SlackMessagePayload.from_payload(payload)
		except PayloadValidationError as exc:
			return ConnectorResult(ok=False, error=f"Slack: {exc}")
		body: dict[str, Any] = {"text": model.text}
		blocks = model.blocks
		if blocks:
			body["blocks"] = blocks
		try:
			async with httpx.AsyncClient(timeout=10.0) as client:
				r = await send_with_policy(
					connector_id=self.connector_id,
					policy=self._policy,
					send=lambda: client.post(self._url, json=body),
				)
			if r.is_success:
				return ConnectorResult(ok=True, data={"response": r.text}, status_code=r.status_code)
			return ConnectorResult(ok=False, error=f"Slack {r.status_code}: {r.text}", status_code=r.status_code)
		except Exception as exc:
			_log.error("SlackConnector.execute failed: %s", exc)
			return ConnectorResult(ok=False, error=str(exc))
