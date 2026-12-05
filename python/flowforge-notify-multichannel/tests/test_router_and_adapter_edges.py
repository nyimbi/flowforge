"""Router retry and result handling, adapter configuration guards, and the mail queue transport.

The mail queue adapter takes an injected httpx client, so these tests drive
its real request path through httpx.MockTransport. Nothing leaves the process.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from flowforge.ports.types import NotificationSpec
from flowforge_notify_multichannel.router import MultiChannelNotifier
from flowforge_notify_multichannel.transports import (
	DeliveryResult,
	EmailAdapter,
	MailAdapter,
	SESEmailAdapter,
	SlackAdapter,
)

from .test_router import SequenceAdapter


@pytest.fixture()
def spec() -> NotificationSpec:
	return NotificationSpec(
		template_id="welcome",
		channels=("email",),
		subject_template="Welcome, {{ name }}!",
		body_template="Hello {{ name }}.",
		locale="en",
	)


class _ReturnsRaw:
	"""Adapter whose deliver() returns a raw value rather than a DeliveryResult."""

	channel = "email"

	def __init__(self, value: Any) -> None:
		self._value = value
		self.calls = 0

	async def deliver(self, recipient: str, subject: str, body: str, metadata: dict[str, Any]) -> Any:
		self.calls += 1
		return self._value


async def _render(n: MultiChannelNotifier, spec: NotificationSpec):
	await n.register_template(spec)
	return await n.render("welcome", "en", {"name": "A"})


# ---------------------------------------------------------------- router


def test_router_rejects_zero_delivery_attempts():
	with pytest.raises(ValueError, match="max_delivery_attempts"):
		MultiChannelNotifier(adapters=[], max_delivery_attempts=0)


def test_router_rejects_negative_backoff():
	with pytest.raises(ValueError, match="retry_backoff_seconds"):
		MultiChannelNotifier(adapters=[], retry_backoff_seconds=-1.0)


async def test_none_result_counts_as_delivered(spec):
	adapter = _ReturnsRaw(None)
	n = MultiChannelNotifier(adapters=[adapter], max_delivery_attempts=1)
	rendered = await _render(n, spec)
	assert await n.send("email", "a@b.com", rendered) is True
	assert adapter.calls == 1


async def test_bare_false_result_counts_as_failed_and_retries(spec):
	adapter = _ReturnsRaw(False)
	n = MultiChannelNotifier(adapters=[adapter], max_delivery_attempts=2)
	rendered = await _render(n, spec)
	assert await n.send("email", "a@b.com", rendered) is False
	assert adapter.calls == 2


async def test_retry_backoff_sleeps_between_attempts(spec):
	adapter = SequenceAdapter("email", [RuntimeError("network"), DeliveryResult(ok=True)])
	n = MultiChannelNotifier(adapters=[adapter], max_delivery_attempts=2, retry_backoff_seconds=0.001)
	rendered = await _render(n, spec)
	assert await n.send("email", "a@b.com", rendered) is True
	assert len(adapter.calls) == 2


# ---------------------------------------------------------------- adapter configuration guards


def test_email_adapter_refuses_default_localhost_host(monkeypatch):
	monkeypatch.delenv("SMTP_HOST", raising=False)
	monkeypatch.delenv("SMTP_FROM", raising=False)
	with pytest.raises(ValueError, match="SMTP_HOST is 'localhost'"):
		EmailAdapter()


def test_email_adapter_refuses_placeholder_sender(monkeypatch):
	monkeypatch.delenv("SMTP_FROM", raising=False)
	with pytest.raises(ValueError, match="SMTP_FROM is the placeholder"):
		EmailAdapter(host="smtp.example.org")


def test_ses_adapter_refuses_placeholder_sender(monkeypatch):
	monkeypatch.delenv("SES_FROM_ADDRESS", raising=False)
	with pytest.raises(ValueError, match="SES_FROM_ADDRESS is the placeholder"):
		SESEmailAdapter()


def test_slack_adapter_accepts_explicit_webhook():
	SlackAdapter(webhook_url="https://hooks.example.com/services/T000/B000/XXXX")


def test_mail_adapter_requires_queue_url(monkeypatch):
	monkeypatch.delenv("MAIL_QUEUE_URL", raising=False)
	with pytest.raises(ValueError, match="requires a queue URL"):
		MailAdapter()


# ---------------------------------------------------------------- mail queue transport


def _mail_adapter(handler) -> MailAdapter:
	client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
	return MailAdapter(queue_url="https://queue.example.test/enqueue", from_address="ops@example.test", _http_client=client)


async def test_mail_delivery_posts_job_and_returns_provider_id():
	seen: list[dict[str, Any]] = []

	def handler(request: httpx.Request) -> httpx.Response:
		seen.append(json.loads(request.content))
		return httpx.Response(202, json={"id": "m-1"})

	result = await _mail_adapter(handler).deliver("a@b.com", "Hi", "Body", {"tenant": "t1"})

	assert result.ok is True
	assert result.provider_id == "m-1"
	assert seen[0]["recipient_address"] == "a@b.com"
	assert seen[0]["from_address"] == "ops@example.test"
	assert seen[0]["tenant"] == "t1"


async def test_mail_delivery_accepts_non_json_success_body():
	result = await _mail_adapter(lambda request: httpx.Response(200, content=b"queued")).deliver("a@b.com", "s", "b", {})
	assert result.ok is True
	assert result.provider_id is None


async def test_mail_delivery_reports_queue_http_error():
	result = await _mail_adapter(lambda request: httpx.Response(500, text="queue down")).deliver("a@b.com", "s", "b", {})
	assert result.ok is False
	assert result.error.startswith("mail queue HTTP 500")


async def test_mail_delivery_reports_transport_failure():
	def handler(request: httpx.Request) -> httpx.Response:
		raise httpx.ConnectError("connection refused")

	result = await _mail_adapter(handler).deliver("a@b.com", "s", "b", {})
	assert result.ok is False
	assert "connection refused" in result.error


async def test_mail_delivery_without_queue_url_is_reported_not_raised():
	adapter = _mail_adapter(lambda request: httpx.Response(202))
	adapter._queue_url = ""
	result = await adapter.deliver("a@b.com", "s", "b", {})
	assert result.ok is False
	assert "MAIL_QUEUE_URL" in result.error


async def test_mail_delivery_uses_its_own_client_when_none_injected():
	# Port 9 (discard) is closed locally, so the connection is refused without leaving the host.
	adapter = MailAdapter(queue_url="http://127.0.0.1:9/enqueue", from_address="ops@example.test")
	result = await adapter.deliver("a@b.com", "s", "b", {})
	assert result.ok is False
	assert result.error
