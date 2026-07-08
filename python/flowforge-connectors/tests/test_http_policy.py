from __future__ import annotations

from typing import Any

import httpx
import pytest

from flowforge_connectors import (
	HTTPRateLimitPolicy,
	HTTPRequestPolicy,
	HTTPRetryPolicy,
	HTTPWebhookConnector,
)
from flowforge_connectors.http_policy import send_with_policy


def test_retry_policy_validates_attempts_and_backoff() -> None:
	with pytest.raises(ValueError, match="max_attempts"):
		HTTPRetryPolicy(max_attempts=0)
	with pytest.raises(ValueError, match="backoff"):
		HTTPRetryPolicy(backoff_seconds=-1)
	with pytest.raises(ValueError, match="min_interval"):
		HTTPRateLimitPolicy(min_interval_seconds=-1)


async def test_send_with_policy_retries_retryable_status_and_calls_hook() -> None:
	calls = 0
	sleeps: list[float] = []
	retries: list[tuple[str, int, float, str]] = []

	async def send() -> httpx.Response:
		nonlocal calls
		calls += 1
		if calls == 1:
			return httpx.Response(503, text="try again")
		return httpx.Response(200, json={"ok": True})

	async def sleep(delay: float) -> None:
		sleeps.append(delay)

	async def on_retry(connector_id: str, attempt: int, delay: float, reason: str) -> None:
		retries.append((connector_id, attempt, delay, reason))

	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=2, backoff_seconds=0.5),
		sleep=sleep,
		on_retry=on_retry,
	)

	response = await send_with_policy(connector_id="http_webhook", policy=policy, send=send)

	assert response.status_code == 200
	assert calls == 2
	assert sleeps == [0.5]
	assert retries == [("http_webhook", 1, 0.5, "HTTP 503")]


async def test_send_with_policy_retries_exceptions_when_enabled() -> None:
	calls = 0

	async def send() -> httpx.Response:
		nonlocal calls
		calls += 1
		if calls == 1:
			raise httpx.ConnectError("network")
		return httpx.Response(200, json={"ok": True})

	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=2, backoff_seconds=0),
		sleep=lambda _delay: _noop_sleep(),
	)

	response = await send_with_policy(connector_id="http_webhook", policy=policy, send=send)

	assert response.status_code == 200
	assert calls == 2


async def _noop_sleep() -> None:
	return None


async def test_http_webhook_connector_uses_retry_policy(monkeypatch: pytest.MonkeyPatch) -> None:
	class FakeClient:
		def __init__(self) -> None:
			self.calls: list[dict[str, Any]] = []

		async def __aenter__(self) -> "FakeClient":
			return self

		async def __aexit__(self, *_exc: object) -> None:
			return None

		async def post(self, url: str, *, json: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
			self.calls.append({"url": url, "json": json, "headers": headers})
			if len(self.calls) == 1:
				return httpx.Response(503, text="busy")
			return httpx.Response(200, json={"accepted": True})

	fake = FakeClient()

	def make_client(*, timeout: float) -> FakeClient:
		assert timeout == 30.0
		return fake

	import flowforge_connectors.http as http_module

	monkeypatch.setattr(http_module.httpx, "AsyncClient", make_client)
	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=2, backoff_seconds=0),
		sleep=lambda _delay: _noop_sleep(),
	)
	connector = HTTPWebhookConnector("https://example.test/hook", policy=policy)

	result = await connector.execute({"event": "done"})

	assert result.ok is True
	assert result.data == {"accepted": True}
	assert len(fake.calls) == 2
