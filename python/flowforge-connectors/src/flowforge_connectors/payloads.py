"""Typed payload models for connector operations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias, cast

from .base import ConnectorPayload, PayloadInput


class PayloadValidationError(ValueError):
	"""Raised when a dict cannot be converted into a typed connector payload."""


def payload_to_dict(payload: PayloadInput) -> dict[str, Any]:
	if isinstance(payload, Mapping):
		return dict(payload)
	to_payload = getattr(payload, "to_payload", None)
	if callable(to_payload):
		raw = cast(Mapping[str, Any], to_payload())
		return dict(raw)
	raise PayloadValidationError(f"unsupported payload type: {type(payload).__name__}")


def _require_str(payload: Mapping[str, Any], field_name: str) -> str:
	value = payload.get(field_name)
	if not isinstance(value, str) or not value:
		raise PayloadValidationError(f"{field_name!r} must be a non-empty string")
	return value


def _optional_str(payload: Mapping[str, Any], field_name: str, default: str = "") -> str:
	value = payload.get(field_name, default)
	if value is None:
		return default
	if not isinstance(value, str):
		raise PayloadValidationError(f"{field_name!r} must be a string")
	return value


def _mapping(payload: Mapping[str, Any], field_name: str) -> dict[str, Any]:
	value = payload.get(field_name, {})
	if not isinstance(value, Mapping):
		raise PayloadValidationError(f"{field_name!r} must be an object")
	return dict(value)


def _content(value: Any) -> bytes:
	if isinstance(value, bytes):
		return value
	if isinstance(value, str):
		return value.encode("utf-8")
	raise PayloadValidationError("'content' must be bytes or string")


@dataclass(frozen=True)
class HTTPWebhookPayload(ConnectorPayload):
	body: dict[str, Any] = field(default_factory=dict)

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "HTTPWebhookPayload":
		return cls(body=payload_to_dict(payload))

	def to_payload(self) -> dict[str, Any]:
		return dict(self.body)


@dataclass(frozen=True)
class SlackMessagePayload(ConnectorPayload):
	text: str
	blocks: list[dict[str, Any]] | None = None

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "SlackMessagePayload":
		data = payload_to_dict(payload)
		blocks = data.get("blocks")
		if blocks is not None:
			if not isinstance(blocks, Sequence) or isinstance(blocks, (str, bytes)):
				raise PayloadValidationError("'blocks' must be a list of objects")
			if not all(isinstance(block, Mapping) for block in blocks):
				raise PayloadValidationError("'blocks' must be a list of objects")
			blocks = [dict(block) for block in blocks]
		return cls(text=_require_str(data, "text"), blocks=blocks)

	def to_payload(self) -> dict[str, Any]:
		data: dict[str, Any] = {"text": self.text}
		if self.blocks is not None:
			data["blocks"] = [dict(block) for block in self.blocks]
		return data


@dataclass(frozen=True)
class TwilioSMSPayload(ConnectorPayload):
	to: str
	body: str

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "TwilioSMSPayload":
		data = payload_to_dict(payload)
		return cls(to=_require_str(data, "to"), body=_require_str(data, "body"))

	def to_payload(self) -> dict[str, Any]:
		return {"to": self.to, "body": self.body}


RedisOperation: TypeAlias = Literal["get", "set", "publish", "lpush"]


@dataclass(frozen=True)
class RedisGetPayload(ConnectorPayload):
	key: str
	op: Literal["get"] = "get"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "RedisGetPayload":
		data = payload_to_dict(payload)
		return cls(key=_require_str(data, "key"))

	def to_payload(self) -> dict[str, Any]:
		return {"op": self.op, "key": self.key}


@dataclass(frozen=True)
class RedisSetPayload(ConnectorPayload):
	key: str
	value: Any
	ttl_seconds: int | None = None
	op: Literal["set"] = "set"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "RedisSetPayload":
		data = payload_to_dict(payload)
		ttl = data.get("ttl_seconds")
		if ttl is not None and not isinstance(ttl, int):
			raise PayloadValidationError("'ttl_seconds' must be an integer")
		return cls(key=_require_str(data, "key"), value=data.get("value"), ttl_seconds=ttl)

	def to_payload(self) -> dict[str, Any]:
		data = {"op": self.op, "key": self.key, "value": self.value}
		if self.ttl_seconds is not None:
			data["ttl_seconds"] = self.ttl_seconds
		return data


@dataclass(frozen=True)
class RedisPublishPayload(ConnectorPayload):
	channel: str
	value: Any
	op: Literal["publish"] = "publish"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "RedisPublishPayload":
		data = payload_to_dict(payload)
		return cls(channel=_require_str(data, "channel"), value=data.get("value"))

	def to_payload(self) -> dict[str, Any]:
		return {"op": self.op, "channel": self.channel, "value": self.value}


@dataclass(frozen=True)
class RedisLPushPayload(ConnectorPayload):
	key: str
	value: Any
	op: Literal["lpush"] = "lpush"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "RedisLPushPayload":
		data = payload_to_dict(payload)
		return cls(key=_require_str(data, "key"), value=data.get("value"))

	def to_payload(self) -> dict[str, Any]:
		return {"op": self.op, "key": self.key, "value": self.value}


REDIS_PAYLOAD_MODELS = {
	"get": RedisGetPayload,
	"set": RedisSetPayload,
	"publish": RedisPublishPayload,
	"lpush": RedisLPushPayload,
}


def parse_redis_payload(payload: PayloadInput) -> ConnectorPayload:
	data = payload_to_dict(payload)
	op = data.get("op", "get")
	model = REDIS_PAYLOAD_MODELS.get(str(op))
	if model is None:
		raise PayloadValidationError(f"RedisConnector: unknown op {op!r}")
	return model.from_payload(data)


@dataclass(frozen=True)
class S3PresignedPutPayload(ConnectorPayload):
	presigned_url: str
	content: bytes
	content_type: str = "application/octet-stream"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "S3PresignedPutPayload":
		data = payload_to_dict(payload)
		return cls(
			presigned_url=_require_str(data, "presigned_url"),
			content=_content(data.get("content", b"")),
			content_type=_optional_str(data, "content_type", "application/octet-stream"),
		)

	def to_payload(self) -> dict[str, Any]:
		return {
			"presigned_url": self.presigned_url,
			"content": self.content,
			"content_type": self.content_type,
		}


@dataclass(frozen=True)
class S3PutObjectPayload(ConnectorPayload):
	bucket: str
	key: str
	content: bytes
	content_type: str = "application/octet-stream"

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "S3PutObjectPayload":
		data = payload_to_dict(payload)
		return cls(
			bucket=_require_str(data, "bucket"),
			key=_require_str(data, "key"),
			content=_content(data.get("content", b"")),
			content_type=_optional_str(data, "content_type", "application/octet-stream"),
		)

	def to_payload(self) -> dict[str, Any]:
		return {
			"bucket": self.bucket,
			"key": self.key,
			"content": self.content,
			"content_type": self.content_type,
		}


def parse_s3_payload(payload: PayloadInput) -> S3PresignedPutPayload | S3PutObjectPayload:
	data = payload_to_dict(payload)
	if data.get("presigned_url"):
		return S3PresignedPutPayload.from_payload(data)
	return S3PutObjectPayload.from_payload(data)


HubSpotOperation: TypeAlias = Literal[
	"create_contact",
	"update_contact",
	"create_deal",
	"update_deal",
]


@dataclass(frozen=True)
class HubSpotObjectPayload(ConnectorPayload):
	op: HubSpotOperation
	properties: dict[str, Any]
	id: str | None = None

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "HubSpotObjectPayload":
		data = payload_to_dict(payload)
		op = data.get("op")
		if op not in {"create_contact", "update_contact", "create_deal", "update_deal"}:
			raise PayloadValidationError(f"HubSpotConnector: unknown op {op!r}")
		object_id = data.get("id")
		if str(op).startswith("update_") and not object_id:
			raise PayloadValidationError("'id' is required for HubSpot update operations")
		return cls(op=op, properties=_mapping(data, "properties"), id=object_id)

	def to_payload(self) -> dict[str, Any]:
		data: dict[str, Any] = {"op": self.op, "properties": dict(self.properties)}
		if self.id is not None:
			data["id"] = self.id
		return data


@dataclass(frozen=True)
class PostgresQueryPayload(ConnectorPayload):
	sql: str
	params: dict[str, Any] = field(default_factory=dict)

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "PostgresQueryPayload":
		data = payload_to_dict(payload)
		return cls(sql=_require_str(data, "sql"), params=_mapping(data, "params"))

	def to_payload(self) -> dict[str, Any]:
		return {"sql": self.sql, "params": dict(self.params)}


@dataclass(frozen=True)
class SMTPEmailPayload(ConnectorPayload):
	to: str
	subject: str = "(no subject)"
	body: str = ""
	body_html: str = ""

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "SMTPEmailPayload":
		data = payload_to_dict(payload)
		return cls(
			to=_require_str(data, "to"),
			subject=_optional_str(data, "subject", "(no subject)"),
			body=_optional_str(data, "body", ""),
			body_html=_optional_str(data, "body_html", ""),
		)

	def to_payload(self) -> dict[str, Any]:
		return {
			"to": self.to,
			"subject": self.subject,
			"body": self.body,
			"body_html": self.body_html,
		}


@dataclass(frozen=True)
class PassthroughPayload(ConnectorPayload):
	body: dict[str, Any] = field(default_factory=dict)

	@classmethod
	def from_payload(cls, payload: PayloadInput) -> "PassthroughPayload":
		return cls(body=payload_to_dict(payload))

	def to_payload(self) -> dict[str, Any]:
		return dict(self.body)


__all__ = [
	"HTTPWebhookPayload",
	"HubSpotObjectPayload",
	"HubSpotOperation",
	"PassthroughPayload",
	"PayloadValidationError",
	"PostgresQueryPayload",
	"REDIS_PAYLOAD_MODELS",
	"RedisGetPayload",
	"RedisLPushPayload",
	"RedisOperation",
	"RedisPublishPayload",
	"RedisSetPayload",
	"S3PresignedPutPayload",
	"S3PutObjectPayload",
	"SMTPEmailPayload",
	"SlackMessagePayload",
	"TwilioSMSPayload",
	"parse_redis_payload",
	"parse_s3_payload",
	"payload_to_dict",
]
