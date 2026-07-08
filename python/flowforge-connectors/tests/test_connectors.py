"""Basic tests for flowforge-connectors."""

from __future__ import annotations

import dataclasses
import sys
from unittest.mock import MagicMock, patch

import pytest

from flowforge_connectors.base import ConnectorBase, ConnectorResult
from flowforge_connectors.github import GitHubWebhookVerifier
from flowforge_connectors.http import HTTPWebhookConnector
from flowforge_connectors.payloads import (
	PassthroughPayload,
	RedisSetPayload,
	SlackMessagePayload,
	TwilioSMSPayload,
)
from flowforge_connectors.redis_conn import RedisConnector
from flowforge_connectors.s3 import S3Connector
from flowforge_connectors.slack import SlackConnector
from flowforge_connectors.stripe import StripeWebhookVerifier


# ---------------------------------------------------------------------------
# ConnectorResult
# ---------------------------------------------------------------------------

async def test_connector_result_is_frozen():
	r = ConnectorResult(ok=True, data={"x": 1})
	assert dataclasses.is_dataclass(r)
	with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
		r.ok = False  # type: ignore[misc]


async def test_connector_result_defaults():
	r = ConnectorResult(ok=False, error="boom")
	assert r.data == {}
	assert r.status_code is None
	assert r.error == "boom"


async def test_connector_base_async_context_manager_calls_close():
	class CloseTrackingConnector(ConnectorBase):
		connector_id = "close_tracking"

		def __init__(self) -> None:
			self.closed = False

		async def execute(self, payload):
			_ = payload
			return ConnectorResult(ok=True)

		async def close(self) -> None:
			self.closed = True

	connector = CloseTrackingConnector()
	async with connector as entered:
		assert entered is connector
		assert connector.closed is False
	assert connector.closed is True


async def test_connector_base_verify_webhook_fails_closed_by_default():
	class DefaultWebhookConnector(ConnectorBase):
		connector_id = "default_webhook"

		async def execute(self, payload):
			_ = payload
			return ConnectorResult(ok=True)

	connector = DefaultWebhookConnector()
	assert await connector.verify_webhook(b"{}", {}) is False


# ---------------------------------------------------------------------------
# HTTPWebhookConnector
# ---------------------------------------------------------------------------

async def test_http_connector_raises_on_empty_url():
	with pytest.raises(ValueError, match="URL"):
		HTTPWebhookConnector("")


async def test_http_connector_accepts_valid_url():
	c = HTTPWebhookConnector("https://example.com/hook")
	assert c.connector_id == "http_webhook"
	assert "post_json" in c.payload_models


# ---------------------------------------------------------------------------
# SlackConnector
# ---------------------------------------------------------------------------

async def test_slack_connector_raises_on_empty_url():
	with pytest.raises(ValueError, match="webhook_url"):
		SlackConnector("")


async def test_slack_connector_accepts_valid_url():
	c = SlackConnector("https://hooks.slack.com/services/T000/B000/xxxx")
	assert c.connector_id == "slack"
	assert c.payload_models["post_message"] is SlackMessagePayload


async def test_slack_connector_rejects_invalid_typed_payload_shape():
	c = SlackConnector("https://hooks.slack.com/services/T000/B000/xxxx")
	result = await c.execute({})
	assert result.ok is False
	assert "text" in (result.error or "")


# ---------------------------------------------------------------------------
# StripeWebhookVerifier
# ---------------------------------------------------------------------------

async def test_stripe_verifier_raises_on_empty_secret():
	with pytest.raises(ValueError, match="webhook_secret"):
		StripeWebhookVerifier("")


async def test_stripe_verify_webhook_missing_signature():
	v = StripeWebhookVerifier("whsec_test")
	result = await v.verify_webhook(b'{"type":"test"}', {})
	assert result is False


async def test_stripe_verify_webhook_empty_signature_header():
	v = StripeWebhookVerifier("whsec_test")
	result = await v.verify_webhook(b'{"type":"test"}', {"Stripe-Signature": ""})
	assert result is False


async def test_webhook_verifiers_accept_passthrough_payload_model():
	payload = PassthroughPayload({"event": "ping"})
	assert (await StripeWebhookVerifier("whsec_test").execute(payload)).data == {"event": "ping"}
	assert (await GitHubWebhookVerifier("secret").execute(payload)).data == {"event": "ping"}


# ---------------------------------------------------------------------------
# GitHubWebhookVerifier
# ---------------------------------------------------------------------------

async def test_github_verifier_raises_on_empty_secret():
	with pytest.raises(ValueError, match="secret"):
		GitHubWebhookVerifier("")


async def test_github_verify_webhook_missing_signature():
	v = GitHubWebhookVerifier("mysecret")
	result = await v.verify_webhook(b'{"action":"opened"}', {})
	assert result is False


async def test_github_verify_webhook_wrong_prefix():
	v = GitHubWebhookVerifier("mysecret")
	result = await v.verify_webhook(b'{"action":"opened"}', {"X-Hub-Signature-256": "sha1=deadbeef"})
	assert result is False


# ---------------------------------------------------------------------------
# RedisConnector — ImportError path
# ---------------------------------------------------------------------------

async def test_redis_connector_returns_error_when_not_installed():
	c = RedisConnector("redis://localhost:6379/0")
	# Temporarily hide the redis module
	with patch.dict(sys.modules, {"redis": None, "redis.asyncio": None}):
		result = await c.execute({"op": "get", "key": "foo"})
	assert result.ok is False
	assert "not installed" in (result.error or "")


async def test_redis_connector_unknown_op():
	"""Without a real Redis server the ImportError fires first, but we can
	verify the unknown-op branch by monkeypatching the import."""
	import types

	fake_redis = types.ModuleType("redis")
	fake_asyncio = types.ModuleType("redis.asyncio")

	# Build a minimal async client mock that supports unknown op
	class FakeClient:
		async def get(self, key): return None
		async def aclose(self): pass

	fake_asyncio.from_url = lambda *a, **kw: FakeClient()
	fake_redis.asyncio = fake_asyncio

	with patch.dict(sys.modules, {"redis": fake_redis, "redis.asyncio": fake_asyncio}):
		c = RedisConnector()
		result = await c.execute({"op": "noop", "key": "k"})

	assert result.ok is False
	assert "unknown op" in (result.error or "")


async def test_redis_connector_accepts_typed_set_payload():
	import types

	fake_redis = types.ModuleType("redis")
	fake_asyncio = types.ModuleType("redis.asyncio")

	class FakeClient:
		def __init__(self) -> None:
			self.set_calls = []

		async def set(self, key, value, ex=None):
			self.set_calls.append((key, value, ex))

		async def aclose(self):
			pass

	client = FakeClient()
	fake_asyncio.from_url = lambda *a, **kw: client
	fake_redis.asyncio = fake_asyncio

	with patch.dict(sys.modules, {"redis": fake_redis, "redis.asyncio": fake_asyncio}):
		c = RedisConnector()
		result = await c.execute(RedisSetPayload(key="k", value="v", ttl_seconds=30))

	assert result.ok is True
	assert result.data == {"key": "k"}
	assert client.set_calls == [("k", "v", 30)]


# ---------------------------------------------------------------------------
# S3Connector — missing bucket+key and no presigned_url
# ---------------------------------------------------------------------------

async def test_s3_connector_error_without_required_fields():
	c = S3Connector()
	result = await c.execute({"content": b"hello"})
	assert result.ok is False
	assert "bucket" in (result.error or "") or "presigned_url" in (result.error or "")


async def test_s3_connector_accepts_constructor_defaults():
	c = S3Connector(region="eu-west-1")
	assert c.connector_id == "s3"


def test_connector_payload_models_are_exported_and_round_trip():
	slack = SlackMessagePayload(text="hello")
	assert slack.to_payload() == {"text": "hello"}
	assert SlackMessagePayload.from_payload(slack) == slack
	twilio = TwilioSMSPayload(to="+15551234567", body="hello")
	assert twilio.to_payload() == {"to": "+15551234567", "body": "hello"}
	assert TwilioSMSPayload.from_payload(twilio) == twilio
