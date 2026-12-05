"""WebSocket fan-out hub.

Single in-process pub/sub. The runtime router ``await``s
:meth:`WorkflowEventsHub.publish` after every state-changing event;
WebSocket subscribers receive the JSON envelope as a text frame.

E-41 hardening (audit-fix-plan §4.2, §4.3):

* **FA-03**.  WS auth now flows through :class:`WSPrincipalExtractor`
  which receives the :class:`WebSocket` directly.  The legacy
  HTTP-scope-spoof trampoline is gone — pre-fix the framework mutated
  ``websocket.scope['type']`` from ``"websocket"`` to ``"http"`` so a
  ``Request``-shaped extractor would parse cookies, but that lied to
  any code downstream that read ``scope['type']``.
* **FA-04**.  The hub is now per-FastAPI-app.  ``mount_routers`` builds
  a fresh :class:`WorkflowEventsHub` and pins it to ``app.state``;
  ``get_events_hub`` is overridden as a FastAPI dependency on each
  app, so two apps in the same process never share subscribers and
  cross-test leak is structurally impossible.

The default hub is in-process. Hosts that need multi-process or
multi-host delivery can pass an optional broker fan-out adapter
(Redis pub/sub, NATS, or Postgres LISTEN/NOTIFY) to ``mount_routers``.
The hub still mediates the local connection set so tests can verify the
WS contract end-to-end with ``httpx.ASGITransport``-equivalent clients.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from flowforge.ports.types import Principal

from .auth import (
	PrincipalExtractor,
	WSPrincipalExtractor,
	resolve_principal_extractor,
)
from .fanout import WorkflowEventEnvelope, WorkflowEventsFanout


logger = logging.getLogger(__name__)


class WorkflowEventsHub:
	"""In-process broadcast hub.

	Subscribers receive a fresh :class:`asyncio.Queue`; the hub fans out
	every published envelope to every queue. When a fan-out adapter is
	configured, local publishes are also forwarded to the broker and broker
	messages are delivered back into the local queues without echoing.
	"""

	def __init__(
		self,
		*,
		max_queue_size: int = 256,
		fanout: WorkflowEventsFanout | None = None,
	) -> None:
		assert max_queue_size > 0, "max_queue_size must be positive"
		self._max_queue_size = max_queue_size
		self._subscribers: set[asyncio.Queue[WorkflowEventEnvelope]] = set()
		self._lock = asyncio.Lock()
		self._fanout_lock = asyncio.Lock()
		self._fanout = fanout
		self._fanout_started = False
		self._published_total = 0
		self._delivered_total = 0
		self._dropped_total = 0
		self._fanout_published_total = 0
		self._fanout_received_total = 0
		self._fanout_errors_total = 0

	async def subscribe(self) -> asyncio.Queue[WorkflowEventEnvelope]:
		await self.start_fanout()
		queue: asyncio.Queue[WorkflowEventEnvelope] = asyncio.Queue(maxsize=self._max_queue_size)
		async with self._lock:
			self._subscribers.add(queue)
		return queue

	async def unsubscribe(self, queue: asyncio.Queue[WorkflowEventEnvelope]) -> None:
		async with self._lock:
			self._subscribers.discard(queue)

	async def publish(
		self,
		envelope: WorkflowEventEnvelope,
		*,
		_from_fanout: bool = False,
	) -> int:
		"""Fan out *envelope* to every subscriber; return delivered count."""

		delivered = await self._publish_local(envelope)
		if not _from_fanout and self._fanout is not None:
			await self.start_fanout()
			try:
				await self._fanout.publish(envelope)
				self._fanout_published_total += 1
			except Exception as exc:  # noqa: BLE001 - WS fanout must not fail writes
				self._fanout_errors_total += 1
				logger.warning("flowforge-fastapi: broker fanout publish failed: %s", exc)
		return delivered

	async def deliver_external(self, envelope: WorkflowEventEnvelope) -> None:
		"""Deliver a broker-originated envelope to local subscribers only."""

		self._fanout_received_total += 1
		await self.publish(envelope, _from_fanout=True)

	async def start_fanout(self) -> None:
		if self._fanout is None or self._fanout_started:
			return
		async with self._fanout_lock:
			if self._fanout is None or self._fanout_started:
				return  # pragma: no cover
			try:
				await self._fanout.start(self.deliver_external)
				self._fanout_started = True
			except Exception as exc:  # noqa: BLE001 - local WS should still work  # pragma: no cover
				self._fanout_errors_total += 1  # pragma: no cover
				logger.warning("flowforge-fastapi: broker fanout start failed: %s", exc)  # pragma: no cover

	async def stop_fanout(self) -> None:
		if self._fanout is None or not self._fanout_started:
			return  # pragma: no cover
		async with self._fanout_lock:
			if self._fanout is None or not self._fanout_started:
				return  # pragma: no cover
			try:
				await self._fanout.stop()
			except Exception as exc:  # noqa: BLE001 - shutdown should proceed  # pragma: no cover
				self._fanout_errors_total += 1  # pragma: no cover
				logger.warning("flowforge-fastapi: broker fanout stop failed: %s", exc)  # pragma: no cover
			finally:
				self._fanout_started = False

	async def _publish_local(self, envelope: WorkflowEventEnvelope) -> int:
		async with self._lock:
			targets = list(self._subscribers)
			self._published_total += 1
		delivered = 0
		dropped = 0
		for q in targets:
			try:
				q.put_nowait(envelope)
				delivered += 1
			except asyncio.QueueFull:
				dropped += 1
				logger.warning("flowforge-fastapi: hub subscriber queue full; dropping")
		self._delivered_total += delivered
		self._dropped_total += dropped
		return delivered

	def subscriber_count(self) -> int:
		return len(self._subscribers)

	def metrics(self) -> dict[str, int]:
		"""Return dependency-free counters for host readiness/metrics endpoints."""

		return {
			"subscribers": len(self._subscribers),
			"max_queue_size": self._max_queue_size,
			"published_total": self._published_total,
			"delivered_total": self._delivered_total,
			"dropped_total": self._dropped_total,
			"fanout_published_total": self._fanout_published_total,
			"fanout_received_total": self._fanout_received_total,
			"fanout_errors_total": self._fanout_errors_total,
		}

	def prometheus_text(self, *, prefix: str = "flowforge_fastapi_ws") -> str:
		"""Render hub counters in Prometheus text exposition format."""

		metrics = self.metrics()
		lines = [
			f"# HELP {prefix}_subscribers Current WebSocket subscribers.",
			f"# TYPE {prefix}_subscribers gauge",
			f"{prefix}_subscribers {metrics['subscribers']}",
			f"# HELP {prefix}_published_envelopes_total WebSocket envelopes published.",
			f"# TYPE {prefix}_published_envelopes_total counter",
			f"{prefix}_published_envelopes_total {metrics['published_total']}",
			f"# HELP {prefix}_delivered_envelopes_total WebSocket envelopes delivered to subscribers.",
			f"# TYPE {prefix}_delivered_envelopes_total counter",
			f"{prefix}_delivered_envelopes_total {metrics['delivered_total']}",
			f"# HELP {prefix}_dropped_envelopes_total WebSocket envelopes dropped for full subscriber queues.",
			f"# TYPE {prefix}_dropped_envelopes_total counter",
			f"{prefix}_dropped_envelopes_total {metrics['dropped_total']}",
			f"# HELP {prefix}_fanout_published_envelopes_total WebSocket envelopes published to broker fanout.",
			f"# TYPE {prefix}_fanout_published_envelopes_total counter",
			f"{prefix}_fanout_published_envelopes_total {metrics['fanout_published_total']}",
			f"# HELP {prefix}_fanout_received_envelopes_total WebSocket envelopes received from broker fanout.",
			f"# TYPE {prefix}_fanout_received_envelopes_total counter",
			f"{prefix}_fanout_received_envelopes_total {metrics['fanout_received_total']}",
			f"# HELP {prefix}_fanout_errors_total WebSocket broker fanout errors.",
			f"# TYPE {prefix}_fanout_errors_total counter",
			f"{prefix}_fanout_errors_total {metrics['fanout_errors_total']}",
		]
		return "\n".join(lines) + "\n"

	def clear(self) -> None:
		"""Drop every subscriber. Tests use this between cases."""

		self._subscribers.clear()
		self._published_total = 0
		self._delivered_total = 0
		self._dropped_total = 0
		self._fanout_published_total = 0
		self._fanout_received_total = 0
		self._fanout_errors_total = 0


# Module-level singleton kept ONLY as the default returned by
# :func:`get_events_hub` when no app-scoped override is wired (e.g.
# the legacy code path that reaches ``get_events_hub`` without going
# through ``mount_routers``).  E-41 / FA-04: ``mount_routers`` overrides
# this dependency with the per-app hub stored on ``app.state``.
_hub = WorkflowEventsHub()


def get_events_hub() -> WorkflowEventsHub:
	"""Return the default :class:`WorkflowEventsHub`.

	FastAPI apps wired via :func:`flowforge_fastapi.mount_routers`
	override this dependency to return the app-scoped hub on
	``app.state.flowforge_events_hub``; tests that build a router
	directly without ``mount_routers`` keep using the module default.
	"""

	return _hub


class _HTTPOnlyAdapter:
	"""Adapter that wraps a :class:`PrincipalExtractor` so it can be used
	as a :class:`WSPrincipalExtractor`.

	E-41 / FA-03: even when a host opts in to this shim for backward
	compatibility, the WebSocket scope is NEVER mutated.  Cookie /
	header reads happen against the WS scope directly via
	``websocket.cookies`` and ``websocket.headers``, both of which
	starlette already exposes natively.

	If the underlying HTTP extractor *needs* a real :class:`Request`
	(e.g. it inspects ``request.url`` or anything beyond cookies/headers),
	this adapter is the wrong tool — supply a native
	:class:`WSPrincipalExtractor` instead.
	"""

	def __init__(self, http_extractor: PrincipalExtractor) -> None:
		self._http = http_extractor

	async def __call__(self, websocket: WebSocket) -> Principal:
		# Build a faux Request from the WS-side cookies/headers without
		# mutating the original scope.  The faux scope is constructed
		# fresh and never reused.
		from starlette.requests import Request

		http_scope = {
			"type": "http",
			"method": "GET",
			"path": websocket.scope.get("path", "/"),
			"raw_path": websocket.scope.get("raw_path", b"/"),
			"query_string": websocket.scope.get("query_string", b""),
			"headers": list(websocket.scope.get("headers", [])),
		}
		request = Request(scope=http_scope)
		return await self._http(request)


def build_ws_router(
	*,
	principal_extractor: PrincipalExtractor | None = None,
	ws_principal_extractor: WSPrincipalExtractor | None = None,
	path: str = "/ws",
	allowed_origins: tuple[str, ...] | None = None,
	allow_test_defaults: bool = False,
) -> APIRouter:
	"""Construct the WebSocket router.

	Behaviour:

	* The handshake calls *ws_principal_extractor* (preferred) with the
	  :class:`WebSocket` directly.  If ``ws_principal_extractor`` is None
	  but a legacy ``principal_extractor`` was supplied, the legacy one
	  is wrapped in :class:`_HTTPOnlyAdapter` so the WS scope is read
	  honestly without mutation.  When extraction raises, the socket
	  closes with policy violation (4401).
	* Once connected, the client receives a small ``hello`` frame and
	  then every published envelope.
	* Browser handshakes with an ``Origin`` header are same-origin by
	  default.  Hosts with multiple trusted app origins may pass
	  ``allowed_origins`` as exact origins such as
	  ``("https://admin.example.com",)``.

	E-41 / FA-03: the WS scope is never mutated — pre-fix the framework
	flipped ``scope['type']`` from ``"websocket"`` to ``"http"`` to
	satisfy ``starlette.requests.Request``, which lied to any consumer
	that inspected the scope downstream.
	"""

	resolved_ws_extractor: WSPrincipalExtractor
	if ws_principal_extractor is not None:
		resolved_ws_extractor = ws_principal_extractor
	elif principal_extractor is not None:
		resolved_ws_extractor = _HTTPOnlyAdapter(principal_extractor)
	else:
		resolved_ws_extractor = resolve_principal_extractor(
			None,
			allow_test_defaults=allow_test_defaults,
			surface="build_ws_router",
		)  # type: ignore[assignment]

	router = APIRouter(tags=["flowforge-ws"])

	@router.websocket(path)
	async def ws_endpoint(websocket: WebSocket) -> None:
		if not _validate_ws_origin(websocket, allowed_origins=allowed_origins):
			await websocket.close(code=4403)
			return

		principal = await _extract_ws_principal(websocket, resolved_ws_extractor)
		if principal is None:
			# Already closed inside helper.
			return

		await websocket.accept()
		# E-41 / FA-04: prefer the per-app hub when the WS endpoint runs
		# inside a mount_routers-wired app.  ``app.state`` is reachable
		# via ``websocket.app``; fall back to the module default for
		# router-direct test setups.
		hub = _hub_for(websocket)
		queue = await hub.subscribe()
		try:
			await websocket.send_text(
				json.dumps(
					{
						"type": "hello",
						"user_id": principal.user_id,
					}
				)
			)
			while True:
				try:
					envelope = await queue.get()
				except asyncio.CancelledError:
					break
				await websocket.send_text(json.dumps(envelope))
		except WebSocketDisconnect:  # pragma: no cover - ASGI clients cancel queue waits
			pass
		finally:
			await hub.unsubscribe(queue)

	return router


def _validate_ws_origin(
	websocket: WebSocket,
	*,
	allowed_origins: tuple[str, ...] | None,
) -> bool:
	"""Return whether the WebSocket ``Origin`` is trusted.

	Browsers send ``Origin`` for WebSocket handshakes; non-browser
	clients often do not.  Missing Origin is allowed so CLIs and tests
	can connect, while browser-originated handshakes must either match
	an explicit host allow-list or the request host.
	"""

	origin = websocket.headers.get("origin")
	if not origin:
		return True

	if allowed_origins:
		normalized = origin.rstrip("/")
		if "*" in allowed_origins or normalized in {
			item.rstrip("/") for item in allowed_origins
		}:
			return True

	origin_url = urlsplit(origin)
	origin_scheme = origin_url.scheme.lower()
	origin_host = origin_url.netloc.lower()
	ws_scheme = str(websocket.url.scheme).lower()
	expected_scheme = "https" if ws_scheme == "wss" else "http"
	request_host = (websocket.headers.get("host") or "").lower()
	return bool(
		origin_scheme
		and origin_host
		and request_host
		and origin_scheme == expected_scheme
		and origin_host == request_host
	)


def _hub_for(websocket: WebSocket) -> WorkflowEventsHub:
	"""Return the per-app hub if one is pinned to ``app.state``, else the default.

	E-41 / FA-04: falling back to the module-level singleton means the WS
	endpoint is NOT running inside a ``mount_routers``-wired app, which is
	a cross-app hub leak.  Increment the metric so operators can detect
	misconfigured deployments.
	"""
	app = getattr(websocket, "app", None)
	if app is not None:
		hub = getattr(app.state, "flowforge_events_hub", None)
		if isinstance(hub, WorkflowEventsHub):
			return hub
	# Cross-app leak: no per-app hub found; emitting metric before falling back.
	try:
		from flowforge import config as _cfg
		_c = _cfg.current()
		if _c.metrics is not None:  # pragma: no branch
			_c.metrics.emit("flowforge_fastapi_hub_cross_app_leak_total", 1.0, {})
	except Exception as _exc:  # pragma: no cover  # pragma: no branch
		import logging as _logging  # pragma: no cover
		_logging.getLogger(__name__).debug("metrics emit failed (hub_cross_app_leak): %s", _exc)  # pragma: no cover
	return _hub


async def _extract_ws_principal(
	websocket: WebSocket,
	extractor: WSPrincipalExtractor,
) -> Principal | None:
	"""Run *extractor* on the live :class:`WebSocket`; close on failure.

	Returns the principal or ``None`` after closing the socket.
	"""
	try:
		principal = await extractor(websocket)
	except HTTPException as exc:
		logger.info("flowforge-fastapi: WS auth rejected (HTTPException %d)", exc.status_code)
		await websocket.close(code=4401)
		return None
	except Exception as exc:  # noqa: BLE001 — close on any auth failure
		logger.info("flowforge-fastapi: WS auth failed: %s", exc)
		await websocket.close(code=4401)
		return None
	return principal


__all__ = [
	"WorkflowEventsHub",
	"build_ws_router",
	"get_events_hub",
]
