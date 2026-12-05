"""Retry, backoff, and rate-limit behaviour of the outbound HTTP policy.

The policy's documented injection points (``sleep`` and ``on_retry``) record
the schedule. The sender is a real coroutine returning real ``httpx.Response``
objects, scripted per attempt.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from flowforge_connectors.http_policy import (
	HTTPRateLimitPolicy,
	HTTPRequestPolicy,
	HTTPRetryPolicy,
	send_with_policy,
)


class _Recorder:
	def __init__(self) -> None:
		self.sleeps: list[float] = []
		self.retries: list[tuple[str, int, float, str]] = []

	async def sleep(self, seconds: float) -> None:
		self.sleeps.append(seconds)

	async def on_retry(self, connector_id: str, attempt: int, delay: float, reason: str) -> None:
		self.retries.append((connector_id, attempt, delay, reason))


def _scripted(outcomes: list[int | Exception]) -> tuple[Callable[[], object], list[int]]:
	calls: list[int] = []

	async def send() -> httpx.Response:
		calls.append(len(calls) + 1)
		outcome = outcomes[len(calls) - 1]
		if isinstance(outcome, Exception):
			raise outcome
		return httpx.Response(outcome, request=httpx.Request("POST", "https://hook.example/x"))

	return send, calls


# ---------------------------------------------------------------- policy construction


@pytest.mark.parametrize(
	("kwargs", "message"),
	[
		({"max_attempts": 0}, "max_attempts must be >= 1"),
		({"backoff_seconds": -1.0}, "backoff_seconds must be >= 0"),
		({"max_backoff_seconds": -1.0}, "max_backoff_seconds must be >= 0"),
	],
)
def test_retry_policy_rejects_invalid_bounds(kwargs: dict[str, float | int], message: str) -> None:
	with pytest.raises(ValueError, match=message):
		HTTPRetryPolicy(**kwargs)


def test_backoff_doubles_each_attempt_and_is_capped() -> None:
	policy = HTTPRetryPolicy(max_attempts=5, backoff_seconds=1.0, max_backoff_seconds=4.0)
	assert [policy.delay_for_attempt(a) for a in (1, 2, 3, 4)] == [1.0, 2.0, 4.0, 4.0]


def test_zero_backoff_means_no_delay() -> None:
	assert HTTPRetryPolicy(max_attempts=3).delay_for_attempt(2) == 0.0


def test_rate_limit_rejects_a_negative_interval() -> None:
	with pytest.raises(ValueError, match="min_interval_seconds must be >= 0"):
		HTTPRateLimitPolicy(min_interval_seconds=-0.5)


async def test_zero_interval_rate_limit_never_sleeps() -> None:
	recorder = _Recorder()
	limiter = HTTPRateLimitPolicy(min_interval_seconds=0)
	await limiter.wait(recorder.sleep)
	await limiter.wait(recorder.sleep)
	assert recorder.sleeps == []


async def test_rate_limit_sleeps_for_the_remaining_interval() -> None:
	recorder = _Recorder()
	limiter = HTTPRateLimitPolicy(min_interval_seconds=60.0)
	await limiter.wait(recorder.sleep)
	await limiter.wait(recorder.sleep)
	assert len(recorder.sleeps) == 1
	assert 0 < recorder.sleeps[0] <= 60.0


# ---------------------------------------------------------------- send_with_policy


async def test_no_policy_sends_exactly_once_and_returns_the_response() -> None:
	send, calls = _scripted([200])
	response = await send_with_policy(connector_id="c", policy=None, send=send)
	assert response.status_code == 200
	assert calls == [1]


async def test_retryable_status_is_retried_until_success() -> None:
	recorder = _Recorder()
	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=3, backoff_seconds=0.5),
		sleep=recorder.sleep,
		on_retry=recorder.on_retry,
	)
	send, calls = _scripted([503, 200])
	response = await send_with_policy(connector_id="billing", policy=policy, send=send)
	assert response.status_code == 200
	assert calls == [1, 2]
	assert recorder.retries == [("billing", 1, 0.5, "HTTP 503")]
	assert recorder.sleeps == [0.5]


async def test_non_retryable_status_is_returned_without_retry() -> None:
	recorder = _Recorder()
	policy = HTTPRequestPolicy(retry=HTTPRetryPolicy(max_attempts=3), sleep=recorder.sleep)
	send, calls = _scripted([404])
	response = await send_with_policy(connector_id="c", policy=policy, send=send)
	assert response.status_code == 404
	assert calls == [1]


async def test_retryable_status_on_the_last_attempt_is_returned_not_raised() -> None:
	policy = HTTPRequestPolicy(retry=HTTPRetryPolicy(max_attempts=2))
	send, calls = _scripted([500, 502])
	response = await send_with_policy(connector_id="c", policy=policy, send=send)
	assert response.status_code == 502
	assert calls == [1, 2]


async def test_transport_error_is_retried_then_succeeds() -> None:
	recorder = _Recorder()
	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=2, backoff_seconds=0.25),
		sleep=recorder.sleep,
		on_retry=recorder.on_retry,
	)
	send, calls = _scripted([httpx.ConnectError("refused"), 200])
	response = await send_with_policy(connector_id="c", policy=policy, send=send)
	assert response.status_code == 200
	assert recorder.retries == [("c", 1, 0.25, "ConnectError")]


async def test_transport_error_on_the_final_attempt_is_raised() -> None:
	policy = HTTPRequestPolicy(retry=HTTPRetryPolicy(max_attempts=2))
	send, _ = _scripted([httpx.ConnectError("down"), httpx.ReadTimeout("slow")])
	with pytest.raises(httpx.ReadTimeout):
		await send_with_policy(connector_id="c", policy=policy, send=send)


async def test_transport_error_is_raised_at_once_when_exceptions_are_not_retried() -> None:
	policy = HTTPRequestPolicy(retry=HTTPRetryPolicy(max_attempts=3, retry_exceptions=False))
	send, calls = _scripted([httpx.ConnectError("down"), 200])
	with pytest.raises(httpx.ConnectError):
		await send_with_policy(connector_id="c", policy=policy, send=send)
	assert calls == [1]


async def test_rate_limit_is_applied_before_each_attempt() -> None:
	recorder = _Recorder()
	policy = HTTPRequestPolicy(
		retry=HTTPRetryPolicy(max_attempts=2),
		rate_limit=HTTPRateLimitPolicy(min_interval_seconds=30.0),
		sleep=recorder.sleep,
	)
	send, calls = _scripted([503, 200])
	response = await send_with_policy(connector_id="c", policy=policy, send=send)
	assert response.status_code == 200
	assert calls == [1, 2]
	assert len(recorder.sleeps) == 1
	assert 0 < recorder.sleeps[0] <= 30.0
