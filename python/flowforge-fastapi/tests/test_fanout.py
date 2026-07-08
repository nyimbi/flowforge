"""Dependency-free tests for optional WebSocket broker fan-out adapters."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from flowforge_fastapi import (
	NatsWorkflowEventsFanout,
	PostgresNotifyWorkflowEventsFanout,
	RedisWorkflowEventsFanout,
)


@pytest.mark.asyncio
async def test_redis_fanout_publishes_json_to_channel() -> None:
	class FakeRedis:
		def __init__(self) -> None:
			self.calls: list[tuple[str, str]] = []

		async def publish(self, channel: str, payload: str) -> None:
			self.calls.append((channel, payload))

	client = FakeRedis()
	adapter = RedisWorkflowEventsFanout(client, channel="ff.ws")

	await adapter.publish({"type": "demo", "n": 1})

	assert client.calls == [("ff.ws", '{"n":1,"type":"demo"}')]


@pytest.mark.asyncio
async def test_redis_fanout_subscribes_and_closes_pubsub() -> None:
	class FakePubSub:
		def __init__(self) -> None:
			self.subscribed: list[str] = []
			self.unsubscribed: list[str] = []
			self.closed = False

		async def subscribe(self, channel: str) -> None:
			self.subscribed.append(channel)

		async def get_message(self, *, ignore_subscribe_messages: bool, timeout: float) -> None:
			_ = ignore_subscribe_messages, timeout
			await asyncio.sleep(0)
			return None

		async def unsubscribe(self, channel: str) -> None:
			self.unsubscribed.append(channel)

		async def close(self) -> None:
			self.closed = True

	class FakeRedis:
		def __init__(self) -> None:
			self.pubsub_instance = FakePubSub()

		def pubsub(self) -> FakePubSub:
			return self.pubsub_instance

	client = FakeRedis()
	adapter = RedisWorkflowEventsFanout(client, channel="ff.ws")

	async def deliver(envelope: dict[str, Any]) -> None:
		_ = envelope

	await adapter.start(deliver)
	await adapter.stop()

	assert client.pubsub_instance.subscribed == ["ff.ws"]
	assert client.pubsub_instance.unsubscribed == ["ff.ws"]
	assert client.pubsub_instance.closed is True


@pytest.mark.asyncio
async def test_nats_fanout_publishes_and_flushes() -> None:
	class FakeNats:
		def __init__(self) -> None:
			self.published: list[tuple[str, bytes]] = []
			self.flushed = 0

		async def publish(self, subject: str, payload: bytes) -> None:
			self.published.append((subject, payload))

		async def flush(self) -> None:
			self.flushed += 1

	client = FakeNats()
	adapter = NatsWorkflowEventsFanout(client, subject="ff.ws")

	await adapter.publish({"type": "demo"})

	assert client.published == [("ff.ws", b'{"type":"demo"}')]
	assert client.flushed == 1


@pytest.mark.asyncio
async def test_nats_fanout_delivers_subscription_messages() -> None:
	class FakeSubscription:
		def __init__(self) -> None:
			self.unsubscribed = False

		async def unsubscribe(self) -> None:
			self.unsubscribed = True

	class FakeNats:
		def __init__(self) -> None:
			self.callback = None
			self.subscription = FakeSubscription()

		async def subscribe(self, subject: str, *, cb) -> FakeSubscription:
			assert subject == "ff.ws"
			self.callback = cb
			return self.subscription

	class Message:
		data = b'{"type":"external"}'

	delivered: list[dict[str, Any]] = []
	client = FakeNats()
	adapter = NatsWorkflowEventsFanout(client, subject="ff.ws")

	async def deliver(envelope: dict[str, Any]) -> None:
		delivered.append(envelope)

	await adapter.start(deliver)
	assert client.callback is not None
	await client.callback(Message())
	await adapter.stop()

	assert delivered == [{"type": "external"}]
	assert client.subscription.unsubscribed is True


@pytest.mark.asyncio
async def test_postgres_notify_fanout_executes_pg_notify() -> None:
	class FakeConnection:
		def __init__(self) -> None:
			self.executed: list[tuple[str, str, str]] = []

		async def execute(self, sql: str, channel: str, payload: str) -> None:
			self.executed.append((sql, channel, payload))

	connection = FakeConnection()
	adapter = PostgresNotifyWorkflowEventsFanout(connection, channel="ff_ws")

	await adapter.publish({"type": "demo", "n": 2})

	sql, channel, payload = connection.executed[0]
	assert sql == "SELECT pg_notify($1, $2)"
	assert channel == "ff_ws"
	assert json.loads(payload) == {"type": "demo", "n": 2}


@pytest.mark.asyncio
async def test_postgres_notify_fanout_delivers_listener_payloads() -> None:
	class FakeConnection:
		def __init__(self) -> None:
			self.listener = None
			self.removed: list[tuple[str, Any]] = []

		async def add_listener(self, channel: str, listener) -> None:
			assert channel == "ff_ws"
			self.listener = listener

		async def remove_listener(self, channel: str, listener) -> None:
			self.removed.append((channel, listener))

	delivered: list[dict[str, Any]] = []
	connection = FakeConnection()
	adapter = PostgresNotifyWorkflowEventsFanout(connection, channel="ff_ws")

	async def deliver(envelope: dict[str, Any]) -> None:
		delivered.append(envelope)

	await adapter.start(deliver)
	assert connection.listener is not None
	connection.listener(connection, 123, "ff_ws", '{"type":"external"}')
	await asyncio.sleep(0)
	await adapter.stop()

	assert delivered == [{"type": "external"}]
	assert connection.removed == [("ff_ws", connection.listener)]


@pytest.mark.asyncio
async def test_postgres_notify_fanout_rejects_oversized_payload() -> None:
	class FakeConnection:
		async def execute(self, sql: str, channel: str, payload: str) -> None:
			_ = sql, channel, payload

	adapter = PostgresNotifyWorkflowEventsFanout(
		FakeConnection(),
		channel="ff_ws",
		max_payload_bytes=8,
	)

	with pytest.raises(ValueError, match="payload exceeds"):
		await adapter.publish({"type": "too-large"})
