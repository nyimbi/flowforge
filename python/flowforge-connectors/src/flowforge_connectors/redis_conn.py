"""Redis get/set/publish connector."""

from __future__ import annotations

import logging
from typing import Any

from .base import ConnectorBase, ConnectorResult, PayloadInput
from .payloads import REDIS_PAYLOAD_MODELS, PayloadValidationError, parse_redis_payload

_log = logging.getLogger(__name__)


class RedisConnector(ConnectorBase):
	"""Execute Redis operations (get, set, publish, lpush).

	Requires ``redis[asyncio]`` to be installed.
	"""

	connector_id = "redis"
	payload_models = REDIS_PAYLOAD_MODELS

	def __init__(self, url: str = "redis://localhost:6379/0") -> None:
		self._url = url

	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		try:
			model = parse_redis_payload(payload)
		except PayloadValidationError as exc:
			return ConnectorResult(ok=False, error=str(exc))
		data = model.to_payload()
		op = data.get("op", "get")
		key = data.get("key", "")
		value = data.get("value")
		channel = data.get("channel", "")

		try:
			import redis.asyncio as aioredis  # type: ignore[import]
			client = aioredis.from_url(self._url, decode_responses=True)
			try:
				if op == "get":
					result = await client.get(key)
					return ConnectorResult(ok=True, data={"value": result})
				elif op == "set":
					ttl = data.get("ttl_seconds")
					await client.set(key, str(value), ex=ttl)
					return ConnectorResult(ok=True, data={"key": key})
				elif op == "publish":
					count = await client.publish(channel, str(value))
					return ConnectorResult(ok=True, data={"receivers": count})
				elif op == "lpush":
					length = await client.lpush(key, str(value))
					return ConnectorResult(ok=True, data={"list_length": length})
				else:
					return ConnectorResult(ok=False, error=f"RedisConnector: unknown op {op!r}")
			finally:
				await client.aclose()
		except ImportError:
			return ConnectorResult(ok=False, error="redis[asyncio] not installed")
		except Exception as exc:
			_log.error("RedisConnector.execute failed: %s", exc)
			return ConnectorResult(ok=False, error=str(exc))
