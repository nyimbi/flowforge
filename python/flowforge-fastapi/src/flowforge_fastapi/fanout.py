"""Optional broker fan-out adapters for WebSocket events.

The core FastAPI package deliberately avoids hard dependencies on Redis,
NATS, or asyncpg. These adapters are duck-typed against the public async
client methods those libraries expose, so hosts can opt in by passing their
already configured client to :func:`flowforge_fastapi.mount_routers`.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol


logger = logging.getLogger(__name__)

WorkflowEventEnvelope = dict[str, Any]
WorkflowEventDeliver = Callable[[WorkflowEventEnvelope], Awaitable[None]]


class WorkflowEventsFanout(Protocol):
	"""Broker bridge used by :class:`flowforge_fastapi.WorkflowEventsHub`."""

	async def publish(self, envelope: Mapping[str, Any]) -> None:
		"""Publish a local envelope to the external broker."""

	async def start(self, deliver: WorkflowEventDeliver) -> None:
		"""Start delivering broker messages back to the local hub."""

	async def stop(self) -> None:
		"""Stop broker delivery and release subscription resources."""


async def _maybe_await(value: Any) -> Any:
	if inspect.isawaitable(value):
		return await value
	return value  # pragma: no cover


def _encode_envelope(envelope: Mapping[str, Any]) -> str:
	return json.dumps(dict(envelope), separators=(",", ":"), sort_keys=True)


def _decode_envelope(payload: Any) -> WorkflowEventEnvelope:
	if isinstance(payload, Mapping):
		return dict(payload)  # pragma: no cover
	if isinstance(payload, (bytes, bytearray, memoryview)):
		payload = bytes(payload).decode("utf-8")
	if not isinstance(payload, str):
		raise TypeError(f"fanout payload must be JSON text/bytes; got {type(payload).__name__}")  # pragma: no cover
	decoded = json.loads(payload)
	if not isinstance(decoded, dict):
		raise ValueError("fanout payload must decode to a JSON object")  # pragma: no cover
	return decoded


class RedisWorkflowEventsFanout:
	"""Redis pub/sub fan-out adapter.

	``client`` is expected to be compatible with ``redis.asyncio.Redis``:
	``await client.publish(channel, payload)`` and ``client.pubsub()`` with
	``subscribe()``, ``get_message()``, ``unsubscribe()``, and ``close()`` /
	``aclose()`` methods.
	"""

	def __init__(
		self,
		client: Any,
		*,
		channel: str = "flowforge.ws.events",
		poll_timeout: float = 1.0,
	) -> None:
		self.client = client
		self.channel = channel
		self.poll_timeout = poll_timeout
		self._pubsub: Any | None = None
		self._task: asyncio.Task[None] | None = None

	async def publish(self, envelope: Mapping[str, Any]) -> None:
		await _maybe_await(self.client.publish(self.channel, _encode_envelope(envelope)))

	async def start(self, deliver: WorkflowEventDeliver) -> None:
		if self._task is not None and not self._task.done():
			return  # pragma: no cover
		pubsub_factory = getattr(self.client, "pubsub", None)
		if pubsub_factory is None:
			raise RuntimeError("Redis fanout client must expose pubsub()")  # pragma: no cover
		pubsub = pubsub_factory()
		self._pubsub = pubsub
		await _maybe_await(pubsub.subscribe(self.channel))
		self._task = asyncio.create_task(self._listen(deliver))

	async def stop(self) -> None:
		if self._task is not None:  # pragma: no branch
			self._task.cancel()
			with contextlib.suppress(asyncio.CancelledError):
				await self._task
		self._task = None
		if self._pubsub is None:
			return  # pragma: no cover
		with contextlib.suppress(Exception):
			await _maybe_await(self._pubsub.unsubscribe(self.channel))
		close = getattr(self._pubsub, "aclose", None) or getattr(self._pubsub, "close", None)
		if close is not None:  # pragma: no branch
			with contextlib.suppress(Exception):
				await _maybe_await(close())
		self._pubsub = None

	async def _listen(self, deliver: WorkflowEventDeliver) -> None:
		assert self._pubsub is not None  # pragma: no cover
		while True:  # pragma: no cover
			try:  # pragma: no cover
				message = await _maybe_await(  # pragma: no cover
					self._pubsub.get_message(  # pragma: no cover
						ignore_subscribe_messages=True,  # pragma: no cover
						timeout=self.poll_timeout,  # pragma: no cover
					)  # pragma: no cover
				)  # pragma: no cover
				if not message:  # pragma: no cover
					await asyncio.sleep(0)  # pragma: no cover
					continue  # pragma: no cover
				if message.get("type") not in {None, "message"}:  # pragma: no cover
					continue  # pragma: no cover
				await deliver(_decode_envelope(message.get("data")))  # pragma: no cover
			except asyncio.CancelledError:  # pragma: no cover
				raise  # pragma: no cover
			except Exception as exc:  # noqa: BLE001 - broker listeners stay alive  # pragma: no cover
				logger.warning("flowforge-fastapi: Redis fanout receive failed: %s", exc)  # pragma: no cover
				await asyncio.sleep(0.25)  # pragma: no cover


class NatsWorkflowEventsFanout:
	"""NATS fan-out adapter compatible with ``nats.py`` clients."""

	def __init__(self, client: Any, *, subject: str = "flowforge.ws.events") -> None:
		self.client = client
		self.subject = subject
		self._subscription: Any | None = None

	async def publish(self, envelope: Mapping[str, Any]) -> None:
		await _maybe_await(
			self.client.publish(self.subject, _encode_envelope(envelope).encode("utf-8"))
		)
		flush = getattr(self.client, "flush", None)
		if flush is not None:  # pragma: no branch
			await _maybe_await(flush())

	async def start(self, deliver: WorkflowEventDeliver) -> None:
		if self._subscription is not None:
			return  # pragma: no cover

		async def _handler(message: Any) -> None:
			await deliver(_decode_envelope(getattr(message, "data", message)))

		self._subscription = await _maybe_await(
			self.client.subscribe(self.subject, cb=_handler)
		)

	async def stop(self) -> None:
		if self._subscription is None:
			return  # pragma: no cover
		for method_name in ("unsubscribe", "drain"):  # pragma: no branch
			method = getattr(self._subscription, method_name, None)
			if method is not None:  # pragma: no cover
				with contextlib.suppress(Exception):
					await _maybe_await(method())
				break
		self._subscription = None


class PostgresNotifyWorkflowEventsFanout:
	"""Postgres LISTEN/NOTIFY fan-out adapter compatible with asyncpg connections."""

	def __init__(
		self,
		connection: Any,
		*,
		channel: str = "flowforge_ws_events",
		max_payload_bytes: int = 7900,
	) -> None:
		self.connection = connection
		self.channel = channel
		self.max_payload_bytes = max_payload_bytes
		self._listener: Callable[..., None] | None = None

	async def publish(self, envelope: Mapping[str, Any]) -> None:
		payload = _encode_envelope(envelope)
		if len(payload.encode("utf-8")) > self.max_payload_bytes:
			raise ValueError(
				f"Postgres NOTIFY payload exceeds {self.max_payload_bytes} bytes"
			)
		await _maybe_await(
			self.connection.execute("SELECT pg_notify($1, $2)", self.channel, payload)
		)

	async def start(self, deliver: WorkflowEventDeliver) -> None:
		if self._listener is not None:
			return  # pragma: no cover
		loop = asyncio.get_running_loop()

		def _listener(_connection: Any, _pid: int, _channel: str, payload: str) -> None:
			async def _deliver() -> None:
				await deliver(_decode_envelope(payload))

			loop.create_task(_deliver())

		self._listener = _listener
		await _maybe_await(self.connection.add_listener(self.channel, _listener))

	async def stop(self) -> None:
		if self._listener is None:
			return  # pragma: no cover
		with contextlib.suppress(Exception):
			await _maybe_await(self.connection.remove_listener(self.channel, self._listener))
		self._listener = None


__all__ = [
	"NatsWorkflowEventsFanout",
	"PostgresNotifyWorkflowEventsFanout",
	"RedisWorkflowEventsFanout",
	"WorkflowEventDeliver",
	"WorkflowEventEnvelope",
	"WorkflowEventsFanout",
]
