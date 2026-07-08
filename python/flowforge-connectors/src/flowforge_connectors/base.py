"""Connector SDK base classes.

A connector bridges an external service (Stripe, GitHub, Slack, etc.) with
flowforge's outbox and notification ports.  Connectors are stateless;
all I/O state lives in the workflow instance context or the external service.

Every connector implements :meth:`execute` which receives a generic
``payload`` dict and returns a :class:`ConnectorResult`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, ClassVar, Protocol, Self, TypeAlias


class ConnectorPayload(Protocol):
	"""Typed payload model accepted by connectors."""

	def to_payload(self) -> dict[str, Any]:
		"""Return the legacy dict shape for compatibility."""
		...


PayloadInput: TypeAlias = dict[str, Any] | ConnectorPayload


@dataclass(frozen=True)
class ConnectorResult:
	"""Return value of :meth:`ConnectorBase.execute`."""

	ok: bool
	data: dict[str, Any] = field(default_factory=dict)
	error: str | None = None
	status_code: int | None = None


class ConnectorBase(ABC):
	"""Abstract base class for all flowforge connectors.

	Subclasses implement :meth:`execute` and optionally :meth:`verify_webhook`
	for inbound webhook verification.
	"""

	#: Human-readable name, used in logs and audit events.
	connector_id: str = "unknown"
	payload_models: ClassVar[dict[str, type[Any]]] = {}
	allow_unsigned_webhooks: ClassVar[bool] = False

	@abstractmethod
	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		"""Execute the connector action described by *payload*.

		Implementations MUST NOT raise — wrap failures in a
		:class:`ConnectorResult` with ``ok=False``.
		"""

	async def close(self) -> None:
		"""Release connector-owned resources.

		Most starter connectors create clients per call and have nothing to
		close. Stateful connectors such as Kafka/SQS override this.
		"""

	async def __aenter__(self) -> Self:
		return self

	async def __aexit__(
		self,
		exc_type: type[BaseException] | None,
		exc: BaseException | None,
		tb: TracebackType | None,
	) -> None:
		_ = exc_type, exc, tb
		await self.close()

	async def verify_webhook(self, body: bytes, headers: dict[str, str]) -> bool:
		"""Verify an inbound webhook signature.

		Returns ``True`` if the signature is valid. The default is
		fail-closed; connectors that intentionally accept unsigned input
		must set ``allow_unsigned_webhooks=True`` or override this method.
		"""
		_ = body, headers
		return self.allow_unsigned_webhooks
