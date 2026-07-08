"""Connector SDK conformance tests.

These tests ratchet the cross-connector contract: operational failures return
structured ``ConnectorResult`` values, timeout exceptions are caught, and
stateful connectors close held clients from async context manager exit.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from unittest.mock import AsyncMock

from flowforge_connectors import (
	ConnectorBase,
	ConnectorResult,
	HTTPWebhookConnector,
	HubSpotConnector,
	KafkaTrigger,
	PostgresQueryConnector,
	RedisConnector,
	S3Connector,
	SMTPConnector,
	SlackConnector,
	SQSTrigger,
	TwilioSMSConnector,
)


@pytest.mark.parametrize(
	("connector", "payload"),
	[
		(SlackConnector("https://hooks.slack.com/services/T/B/x"), {}),
		(TwilioSMSConnector("sid", "token", "+15550000000"), {}),
		(S3Connector(), {}),
		(HubSpotConnector("token"), {"op": "delete_contact"}),
		(PostgresQueryConnector("postgresql+asyncpg://example/db"), {}),
		(SMTPConnector(host="smtp.example", from_addr="noreply@example.com"), {}),
		(RedisConnector(), {"op": "unknown"}),
	],
)
async def test_validation_failures_return_structured_connector_result(
	connector: ConnectorBase,
	payload: dict[str, Any],
) -> None:
	result = await connector.execute(payload)

	assert isinstance(result, ConnectorResult)
	assert result.ok is False
	assert result.error
	assert isinstance(result.data, dict)


async def test_http_timeout_returns_structured_error(monkeypatch: pytest.MonkeyPatch) -> None:
	class FakeClient:
		async def __aenter__(self) -> "FakeClient":
			return self

		async def __aexit__(self, *_exc: object) -> None:
			return None

		async def post(self, *_args: object, **_kwargs: object) -> httpx.Response:
			raise httpx.TimeoutException("timed out")

	def make_client(*, timeout: float) -> FakeClient:
		assert timeout == 30.0
		return FakeClient()

	import flowforge_connectors.http as http_module

	monkeypatch.setattr(http_module.httpx, "AsyncClient", make_client)
	result = await HTTPWebhookConnector("https://example.test/hook").execute({"event": "x"})

	assert result.ok is False
	assert result.error
	assert "timed out" in result.error
	assert isinstance(result.data, dict)


async def test_stateful_triggers_close_from_async_context_manager() -> None:
	kafka_consumer = AsyncMock()
	kafka_consumer.stop = AsyncMock()
	kafka = KafkaTrigger(topic="events", bootstrap_servers="localhost:9092")
	async with kafka:
		kafka._consumer = kafka_consumer
	kafka_consumer.stop.assert_awaited_once()
	assert kafka._consumer is None

	class FakeClientContext:
		def __init__(self) -> None:
			self.closed = False

		async def __aexit__(self, *_exc: object) -> None:
			self.closed = True

	sqs = SQSTrigger(queue_url="https://sqs.us-east-1.amazonaws.com/1/q")
	ctx = FakeClientContext()
	async with sqs:
		sqs._client_ctx = ctx
		sqs._client = object()
	assert ctx.closed is True
	assert sqs._client is None
