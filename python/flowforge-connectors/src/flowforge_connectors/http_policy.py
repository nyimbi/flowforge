"""Retry, backoff, and rate-limit hooks for HTTP-based connectors."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx


SleepCallable = Callable[[float], Awaitable[None]]
RetryHook = Callable[[str, int, float, str], Awaitable[None]]


@dataclass(frozen=True)
class HTTPRetryPolicy:
	"""Retry policy for outbound HTTP connector requests."""

	max_attempts: int = 1
	backoff_seconds: float = 0.0
	max_backoff_seconds: float = 30.0
	retry_status_codes: tuple[int, ...] = (429, 500, 502, 503, 504)
	retry_exceptions: bool = True

	def __post_init__(self) -> None:
		if self.max_attempts < 1:
			raise ValueError("max_attempts must be >= 1")
		if self.backoff_seconds < 0:
			raise ValueError("backoff_seconds must be >= 0")
		if self.max_backoff_seconds < 0:
			raise ValueError("max_backoff_seconds must be >= 0")

	def delay_for_attempt(self, attempt: int) -> float:
		if self.backoff_seconds == 0:
			return 0.0
		return min(self.max_backoff_seconds, self.backoff_seconds * (2 ** max(0, attempt - 1)))


@dataclass
class HTTPRateLimitPolicy:
	"""Simple per-connector minimum interval rate limiter."""

	min_interval_seconds: float
	_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
	_next_allowed_at: float = 0.0

	def __post_init__(self) -> None:
		if self.min_interval_seconds < 0:
			raise ValueError("min_interval_seconds must be >= 0")

	async def wait(self, sleep: SleepCallable) -> None:
		if self.min_interval_seconds == 0:
			return
		async with self._lock:
			now = time.monotonic()
			delay = max(0.0, self._next_allowed_at - now)
			if delay > 0:
				await sleep(delay)
				now = time.monotonic()
			self._next_allowed_at = now + self.min_interval_seconds


@dataclass
class HTTPRequestPolicy:
	"""Composite HTTP execution policy.

	Defaults preserve existing behavior: one attempt, no backoff, no rate
	limit. Tests and hosts can inject ``sleep`` and ``on_retry`` hooks for
	deterministic scheduling/observability.
	"""

	retry: HTTPRetryPolicy = field(default_factory=HTTPRetryPolicy)
	rate_limit: HTTPRateLimitPolicy | None = None
	sleep: SleepCallable = asyncio.sleep
	on_retry: RetryHook | None = None


async def send_with_policy(
	*,
	connector_id: str,
	policy: HTTPRequestPolicy | None,
	send: Callable[[], Awaitable[httpx.Response]],
) -> httpx.Response:
	"""Run an HTTP request callback through retry/rate-limit policy.

	Every attempt before the last is retried on a retryable status or, when
	``retry_exceptions`` is set, on a transport error. The final attempt runs
	outside the loop, so its status or exception is returned or raised as-is.
	"""
	resolved = policy or HTTPRequestPolicy()
	retry = resolved.retry
	for attempt in range(1, retry.max_attempts):
		await _throttle(resolved)
		try:
			response = await send()
		except Exception as exc:
			if not retry.retry_exceptions:
				raise
			await _retry_sleep(
				resolved,
				connector_id=connector_id,
				attempt=attempt,
				reason=type(exc).__name__,
			)
			continue
		if response.status_code not in retry.retry_status_codes:
			return response
		await _retry_sleep(
			resolved,
			connector_id=connector_id,
			attempt=attempt,
			reason=f"HTTP {response.status_code}",
		)
	await _throttle(resolved)
	return await send()


async def _throttle(policy: HTTPRequestPolicy) -> None:
	if policy.rate_limit is not None:
		await policy.rate_limit.wait(policy.sleep)


async def _retry_sleep(
	policy: HTTPRequestPolicy,
	*,
	connector_id: str,
	attempt: int,
	reason: str,
) -> None:
	delay = policy.retry.delay_for_attempt(attempt)
	if policy.on_retry is not None:
		await policy.on_retry(connector_id, attempt, delay, reason)
	if delay > 0:
		await policy.sleep(delay)


__all__ = [
	"HTTPRateLimitPolicy",
	"HTTPRequestPolicy",
	"HTTPRetryPolicy",
	"RetryHook",
	"SleepCallable",
	"send_with_policy",
]
