"""Drain worker — poll outbox table, claim rows, dispatch, retry, DLQ.

Design
------
The outbox table has columns::

    id            TEXT primary key
    kind          TEXT          handler key
    tenant_id     TEXT
    body          TEXT/JSONB    JSON-encoded payload
    status        TEXT          pending | in_flight | dispatched | dead
    retries       INTEGER       attempt count (starts 0)
    created_at    TEXT/TIMESTAMP
    locked_until  TEXT/TIMESTAMP in-flight lease expiry
    last_error    TEXT          last failure message
    correlation_id TEXT
    dedupe_key    TEXT

Claim strategy (PostgreSQL)::

    UPDATE outbox
    SET status='in_flight', locked_until=<now + lock_window>
    WHERE id IN (
        SELECT id FROM outbox
        WHERE status='pending'
           OR (status='in_flight' AND locked_until < <now>)
        ORDER BY created_at ASC
        LIMIT <batch_size>
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id, kind, tenant_id, body, retries, created_at

SQLite compat (for tests): a simpler claim without FOR UPDATE SKIP LOCKED.
Pass ``sqlite_compat=True`` to ``DrainWorker``. **The SQLite code path is
test-only** — single-writer semantics with no connection pool tolerance
(see audit-2026 E-42 / OB-02). Production deployments MUST run on
PostgreSQL with ``pool_size > 1`` if multiple drain workers are desired.

Audit-2026 hardening (E-42, findings OB-01..OB-04)
--------------------------------------------------
* OB-01: ``table`` is validated at constructor against
  ``^[a-zA-Z_][a-zA-Z_0-9.]*$``. Raw ``f"... {self._table} ..."`` is safe
  only because of this whitelist; the security ratchet
  ``scripts/ci/ratchets/no_string_interp_sql.sh`` documents the exception.
* OB-02: ``DrainWorker(..., sqlite_compat=True, pool_size>1)`` raises
  ``RuntimeError``. SQLite is single-writer.
* OB-03: ``reconnect_factory`` callback fires on connection-lost
  exceptions inside ``run_loop``; the worker swaps in a fresh connection
  and resumes draining. ``self.reconnects`` exposes the count for metrics.
* OB-04: ``last_error`` is truncated by UTF-8 byte budget, never
  mid-codepoint. See :func:`_truncate_utf8`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Protocol, runtime_checkable

from flowforge import config as _cfg
from flowforge.engine.backoff import compute_backoff_seconds
from flowforge.ports.types import OutboxEnvelope

from .registry import DispatchError, HandlerRegistry, PermanentDispatchError

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# audit-2026 E-42 / OB-01: table-name whitelist for safe identifier interpolation
# ---------------------------------------------------------------------------

_TABLE_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z_0-9.]*$")


def _validate_table_name(table: str) -> str:
	"""Whitelist-validate a SQL table identifier (audit-2026 OB-01).

	Outbox SQL interpolates the table name directly because asyncpg/aiosqlite
	don't bind identifiers as parameters. The regex enforces the standard
	identifier shape (``schema.table`` accepted via ``.``) so injection
	payloads like ``"x; DROP TABLE foo"`` raise :class:`ValueError` at
	construction rather than reaching the database.
	"""

	if not isinstance(table, str) or not _TABLE_NAME_RE.match(table):
		raise ValueError(
			f"invalid outbox table name {table!r}: must match ^[a-zA-Z_][a-zA-Z_0-9.]*$"
		)
	return table


# ---------------------------------------------------------------------------
# audit-2026 E-42 / OB-04: UTF-8 safe error-string truncation
# ---------------------------------------------------------------------------


def _truncate_utf8(s: str, max_bytes: int = 2000) -> str:
	"""Truncate *s* to at most *max_bytes* UTF-8 bytes — never mid-codepoint.

	A naive ``s[:max_bytes]`` cuts at codepoint count, not byte count, so
	emoji / CJK strings overflow byte-bounded columns. Encoding with
	``errors='replace'`` then decoding with ``errors='ignore'`` discards
	any partial trailing bytes left behind by the byte-level slice.
	"""

	if not isinstance(s, str):
		s = str(s)
	encoded = s.encode("utf-8", errors="replace")
	if len(encoded) <= max_bytes:
		return s
	return encoded[:max_bytes].decode("utf-8", errors="ignore")


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


class OutboxStatus(str, Enum):
    """Lifecycle states for an outbox row."""

    PENDING = "pending"
    IN_FLIGHT = "in_flight"
    DISPATCHED = "dispatched"
    DEAD = "dead"


@dataclass
class OutboxRow:
    """One outbox table row returned by the claim query."""

    id: str
    kind: str
    tenant_id: str
    body: dict[str, Any]
    retries: int
    created_at: datetime
    correlation_id: str | None = None
    dedupe_key: str | None = None


@dataclass
class DrainResult:
    """Counters returned from a single ``run_once`` invocation."""

    dispatched: int = 0
    retried: int = 0
    dead: int = 0
    no_handler: int = 0

    @property
    def total(self) -> int:
        return self.dispatched + self.retried + self.dead + self.no_handler

    def as_dict(self) -> dict[str, int]:
        return {
            "dispatched": self.dispatched,
            "retried": self.retried,
            "dead": self.dead,
            "no_handler": self.no_handler,
        }


@dataclass
class DrainWorkerHealth:
    """Observable worker health and cumulative outcome counters."""

    status: str
    last_run_at: datetime | None
    last_error: str | None
    reconnects: int
    run_errors: int
    total_dispatched: int
    total_retried: int
    total_dead: int
    total_no_handler: int
    last_result: DrainResult

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "last_run_at": self.last_run_at.isoformat() if self.last_run_at else None,
            "last_error": self.last_error,
            "reconnects": self.reconnects,
            "run_errors": self.run_errors,
            "total_dispatched": self.total_dispatched,
            "total_retried": self.total_retried,
            "total_dead": self.total_dead,
            "total_no_handler": self.total_no_handler,
            "last_result": self.last_result.as_dict(),
        }


# ---------------------------------------------------------------------------
# DB protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class DbConnection(Protocol):
    """Thin protocol accepted by DrainWorker.

    Both asyncpg ``Connection`` and aiosqlite ``Connection`` satisfy this
    after the internal _exec / _fetchall wrappers normalize the call style.
    """

    async def execute(self, sql: str, *args: Any) -> Any: ...


# ---------------------------------------------------------------------------
# DrainWorker
# ---------------------------------------------------------------------------


class DrainWorker:
    """Outbox drain worker.

    Parameters
    ----------
    conn:
        An open database connection.  For PostgreSQL pass an asyncpg
        ``Connection``; for SQLite (test mode) pass an aiosqlite ``Connection``
        and set ``sqlite_compat=True``.
    registry:
        The ``HandlerRegistry`` whose handlers will be called.
    backend:
        The backend name passed to ``registry.dispatch``.
    batch_size:
        Max rows to claim per ``run_once`` call.
    max_retries:
        After this many attempts the row moves to DLQ (status='dead').
    dlq_after_seconds:
        Rows older than this also move to DLQ regardless of retry count.
    lock_window_seconds:
        Lease duration for in-flight rows. A row whose ``locked_until`` is in
        the past is reclaimable by any worker.
    table:
        The SQL table name (schema-qualified for PG, plain for SQLite).
    sqlite_compat:
        When ``True`` the worker uses a simpler claim without
        ``FOR UPDATE SKIP LOCKED``. Set this in tests.
    """

    def __init__(
        self,
        conn: Any,
        registry: HandlerRegistry,
        *,
        backend: str = "default",
        batch_size: int = 32,
        max_retries: int = 5,
        dlq_after_seconds: int = 3600,
        lock_window_seconds: int = 60,
        table: str = "outbox",
        sqlite_compat: bool = False,
        pool_size: int = 1,
        reconnect_factory: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        # audit-2026 OB-01: whitelist the table name before it ever reaches SQL.
        self._table = _validate_table_name(table)
        # audit-2026 OB-02: SQLite path is test-only; reject pool_size > 1.
        if sqlite_compat and pool_size > 1:
            raise RuntimeError(
                f"sqlite_compat=True is single-writer; refusing pool_size={pool_size} "
                "(SQLite cannot serialise concurrent writers safely — use PostgreSQL)"
            )
        if pool_size < 1:
            raise ValueError(f"pool_size must be >= 1, got {pool_size}")
        self._conn = conn
        self._registry = registry
        self._backend = backend
        self._batch_size = batch_size
        self._max_retries = max_retries
        self._dlq_after_seconds = dlq_after_seconds
        self._lock_window_seconds = lock_window_seconds
        self._sqlite_compat = sqlite_compat
        self._pool_size = pool_size
        self._reconnect_factory = reconnect_factory
        # audit-2026 OB-03: metric counter — increments each time the worker
        # swaps in a fresh connection from `reconnect_factory`. Read-only for
        # callers (e.g. exposed via Prometheus collector).
        self.reconnects: int = 0
        self._run_errors: int = 0
        self._last_error: str | None = None
        self._last_run_at: datetime | None = None
        self._last_result = DrainResult()
        self._total_dispatched: int = 0
        self._total_retried: int = 0
        self._total_dead: int = 0
        self._total_no_handler: int = 0

    def health(self) -> DrainWorkerHealth:
        """Return a snapshot suitable for readiness probes or metrics export."""

        return DrainWorkerHealth(
            status="degraded" if self._last_error else "ok",
            last_run_at=self._last_run_at,
            last_error=self._last_error,
            reconnects=self.reconnects,
            run_errors=self._run_errors,
            total_dispatched=self._total_dispatched,
            total_retried=self._total_retried,
            total_dead=self._total_dead,
            total_no_handler=self._total_no_handler,
            last_result=DrainResult(
                dispatched=self._last_result.dispatched,
                retried=self._last_result.retried,
                dead=self._last_result.dead,
                no_handler=self._last_result.no_handler,
            ),
        )

    # ------------------------------------------------------------------
    # Schema bootstrap (tests)
    # ------------------------------------------------------------------

    async def setup(self) -> None:
        """Create the outbox table if it doesn't exist.

        In production the table is created by your Alembic migration.
        This method exists so tests can call it on an in-memory SQLite
        database without any migration tooling.
        """
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {self._table} (
            id             TEXT PRIMARY KEY,
            kind           TEXT NOT NULL,
            tenant_id      TEXT NOT NULL DEFAULT '',
            body           TEXT NOT NULL DEFAULT '{{}}',
            status         TEXT NOT NULL DEFAULT 'pending',
            retries        INTEGER NOT NULL DEFAULT 0,
            created_at     TEXT NOT NULL,
            locked_until   TEXT,
            last_error     TEXT,
            correlation_id TEXT,
            dedupe_key     TEXT
        )
        """
        await self._exec(ddl)

    # ------------------------------------------------------------------
    # Enqueue helper
    # ------------------------------------------------------------------

    async def enqueue(self, envelope: OutboxEnvelope, row_id: str | None = None) -> str:
        """Insert one row into the outbox table.

        Parameters
        ----------
        envelope:
            The ``OutboxEnvelope`` to persist.
        row_id:
            Optional explicit row id. Defaults to a UUID7 string.

        Returns
        -------
        str
            The ``id`` of the inserted row.
        """
        if row_id is None:
            try:
                from uuid6 import uuid7  # type: ignore[import-untyped]
                row_id = str(uuid7())
            except ImportError:
                import uuid
                row_id = str(uuid.uuid4())

        now_str = datetime.now(UTC).isoformat()
        sql = (
            "INSERT INTO " + self._table
            + " (id, kind, tenant_id, body, status, retries, created_at, correlation_id, dedupe_key)"
            + " VALUES ($1, $2, $3, $4, 'pending', 0, $5, $6, $7)"
        )
        await self._exec(
            sql,
            row_id,
            envelope.kind,
            envelope.tenant_id,
            json.dumps(envelope.body),
            now_str,
            envelope.correlation_id,
            envelope.dedupe_key,
        )
        return row_id

    # ------------------------------------------------------------------
    # Drain
    # ------------------------------------------------------------------

    async def run_once(
        self,
        batch_size: int | None = None,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> DrainResult:
        """Claim and process at most *batch_size* pending rows.

        When *stop_event* is set, no new batch is claimed and the current row
        finishes. Rows claimed but not yet started go back to ``pending`` at
        once, so another worker takes them without waiting for the lease.

        Returns a ``DrainResult`` with per-outcome counters.
        """
        bs = batch_size if batch_size is not None else self._batch_size
        result = DrainResult()
        if stop_event is not None and stop_event.is_set():
            return result

        try:
            rows = await self._claim_batch(bs)
            for index, row in enumerate(rows):
                if stop_event is not None and stop_event.is_set():
                    await self._release_rows([r.id for r in rows[index:]])
                    break
                await self._process_row(row, result)
        except Exception as exc:
            self._run_errors += 1
            self._last_error = f"{type(exc).__name__}: {exc}"
            self._last_run_at = datetime.now(UTC)
            raise

        self._last_error = None
        self._last_run_at = datetime.now(UTC)
        self._last_result = DrainResult(
            dispatched=result.dispatched,
            retried=result.retried,
            dead=result.dead,
            no_handler=result.no_handler,
        )
        self._total_dispatched += result.dispatched
        self._total_retried += result.retried
        self._total_dead += result.dead
        self._total_no_handler += result.no_handler
        return result

    async def run_loop(
        self,
        *,
        poll_interval_seconds: float = 1.0,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        """Run the drain loop until *stop_event* is set (or forever).

        Intended for use in a background task::

            stop = asyncio.Event()
            task = asyncio.create_task(worker.run_loop(stop_event=stop))
            ...
            stop.set()
            await task
        """
        while stop_event is None or not stop_event.is_set():
            try:
                result = await self.run_once(stop_event=stop_event)
                if result.total > 0:
                    log.debug("drain_once result=%s", result.as_dict())
            except Exception as exc:  # noqa: BLE001
                # audit-2026 OB-03: connection-loss recovery. If a
                # reconnect_factory is registered and the failure looks like
                # a connection-level issue, swap in a fresh connection and
                # resume the loop. Other failures fall through to log+sleep.
                if self._reconnect_factory is not None and _is_connection_lost(exc):
                    log.warning(
                        "outbox connection lost (%s) — reconnecting",
                        type(exc).__name__,
                    )
                    try:
                        new_conn = await self._reconnect_factory()
                    except Exception:  # noqa: BLE001
                        log.exception("outbox reconnect failed")
                    else:
                        self._conn = new_conn
                        self.reconnects += 1
                        log.info("outbox reconnected (count=%d)", self.reconnects)
                else:
                    log.exception("drain_once error")
            await asyncio.sleep(poll_interval_seconds)

    # ------------------------------------------------------------------
    # Internal: claim
    # ------------------------------------------------------------------

    async def _claim_batch(self, batch_size: int) -> list[OutboxRow]:
        now = datetime.now(UTC)
        lock_until = now + timedelta(seconds=self._lock_window_seconds)

        if self._sqlite_compat:
            return await self._claim_sqlite(now, lock_until, batch_size)
        return await self._claim_pg(now, lock_until, batch_size)

    async def _claim_sqlite(
        self,
        now: datetime,
        lock_until: datetime,
        batch_size: int,
    ) -> list[OutboxRow]:
        """SQLite-compatible claim (no FOR UPDATE SKIP LOCKED)."""
        now_str = now.isoformat()
        lock_str = lock_until.isoformat()

        select_sql = (
            "SELECT id FROM " + self._table
            + " WHERE (status = 'pending' AND (locked_until IS NULL OR locked_until < ?))"
            + " OR (status = 'in_flight' AND (locked_until IS NULL OR locked_until < ?))"
            + " ORDER BY created_at ASC LIMIT ?"
        )
        candidate_rows = await self._fetchall(select_sql, now_str, now_str, batch_size)
        if not candidate_rows:
            return []

        ids = [r[0] for r in candidate_rows]
        placeholders = ",".join("?" * len(ids))
        update_sql = (
            "UPDATE " + self._table + " SET status = 'in_flight', locked_until = ?"
            + " WHERE id IN (" + placeholders + ")"
        )
        await self._exec(update_sql, lock_str, *ids)

        fetch_sql = (
            "SELECT id, kind, tenant_id, body, retries, created_at, correlation_id, dedupe_key"
            + " FROM " + self._table + " WHERE id IN (" + placeholders + ")"
        )
        raw = await self._fetchall(fetch_sql, *ids)
        return [self._parse_row(r) for r in raw]

    async def _claim_pg(
        self,
        now: datetime,
        lock_until: datetime,
        batch_size: int,
    ) -> list[OutboxRow]:
        """PostgreSQL claim using FOR UPDATE SKIP LOCKED."""
        sql = (
            "UPDATE " + self._table
            + " SET status = 'in_flight', locked_until = $1"
            + " WHERE id IN ("
            + "    SELECT id FROM " + self._table
            + "     WHERE (status = 'pending' AND (locked_until IS NULL OR locked_until < $2))"
            + "        OR (status = 'in_flight' AND (locked_until IS NULL OR locked_until < $2))" 
            + "     ORDER BY created_at ASC"
            + "     LIMIT $3"
            + "     FOR UPDATE SKIP LOCKED"
            + " )"
            + " RETURNING id, kind, tenant_id, body, retries, created_at, correlation_id, dedupe_key"
        )
        raw = await self._conn.fetch(sql, lock_until, now, batch_size)
        return [self._parse_row(r) for r in raw]

    # ------------------------------------------------------------------
    # Internal: process one row
    # ------------------------------------------------------------------

    async def _process_row(self, row: OutboxRow, result: DrainResult) -> None:
        started = time.monotonic()
        await self._dispatch_row(row, result)
        self._observe_histogram(
            "flowforge_outbox_dispatch_seconds", row.tenant_id, time.monotonic() - started
        )

    async def _dispatch_row(self, row: OutboxRow, result: DrainResult) -> None:
        if not self._registry.has_handler(row.kind, self._backend):
            log.warning("no_handler kind=%r backend=%r row_id=%s", row.kind, self._backend, row.id)
            result.no_handler += 1
            self._emit_outcome(row.tenant_id, "no_handler")
            await self._mark_dead(row.id, last_error=f"no handler for kind={row.kind!r}")
            return

        envelope = OutboxEnvelope(
            kind=row.kind,
            tenant_id=row.tenant_id,
            body=row.body,
            correlation_id=row.correlation_id,
            dedupe_key=row.dedupe_key,
        )

        body = envelope.body or {}
        # Effect-level retry wins as a whole; the workflow-level execution
        # block is the fallback. Fields are never merged across levels.
        policy = body.get("effect_retry") or body.get("execution") or {}
        timeout_seconds = policy.get("timeout_seconds")
        try:
            dispatch = self._registry.dispatch(envelope, backend=self._backend)
            if timeout_seconds is not None:
                await self._run_with_lease(row.id, asyncio.wait_for(dispatch, timeout=float(timeout_seconds)))
            else:
                await self._run_with_lease(row.id, dispatch)
        except DispatchError as exc:
            result.no_handler += 1
            self._emit_outcome(row.tenant_id, "no_handler")
            await self._mark_dead(row.id, last_error=str(exc))
            return
        except PermanentDispatchError as exc:
            result.dead += 1
            self._emit_outcome(row.tenant_id, "dead")
            await self._mark_dead(row.id, last_error=f"PermanentDispatchError: {exc}")
            return
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            age = (datetime.now(UTC) - _ensure_aware(row.created_at)).total_seconds()
            max_attempts = int(policy.get("max_attempts", self._max_retries + 1))
            max_retries = max(0, max_attempts - 1)
            backoff_seconds = int(policy.get("backoff_seconds", 0))
            delay_seconds = int(policy.get("delay_seconds", 0))
            if backoff_seconds > 0:
                backoff_seconds = compute_backoff_seconds(
                    base=backoff_seconds,
                    attempt=row.retries + 1,
                    multiplier=policy.get("backoff_multiplier"),
                    cap=int(policy.get("max_backoff_seconds", 3600)),
                    jitter=float(policy.get("jitter", 0.0)),
                )
            elif delay_seconds > 0 and row.retries == 0:
                backoff_seconds = delay_seconds
            if row.retries + 1 > max_retries or age > self._dlq_after_seconds:
                log.warning(
                    "row_dead id=%s kind=%r retries=%d age=%.0fs err=%s",
                    row.id, row.kind, row.retries, age, last_error,
                )
                result.dead += 1
                self._emit_outcome(row.tenant_id, "dead")
                await self._mark_dead(row.id, last_error=last_error)
            else:
                log.info(
                    "row_retry id=%s kind=%r attempt=%d backoff=%ss err=%s",
                    row.id, row.kind, row.retries + 1, backoff_seconds, last_error,
                )
                result.retried += 1
                self._emit_outcome(row.tenant_id, "retried")
                await self._mark_for_retry(row.id, row.retries + 1, last_error=last_error, backoff_seconds=backoff_seconds)
            return

        result.dispatched += 1
        self._emit_outcome(row.tenant_id, "dispatched")
        await self._mark_dispatched(row.id)

    # ------------------------------------------------------------------
    # Internal: status updates
    # ------------------------------------------------------------------

    def _emit_outcome(self, tenant_id: str, outcome: str) -> None:
        """Count one row outcome as ``flowforge_outbox_<outcome>_total``."""
        metrics = _cfg.current().metrics
        if metrics is None:
            return
        try:
            metrics.emit(f"flowforge_outbox_{outcome}_total", 1.0, {"tenant_id": tenant_id})
        except Exception:  # noqa: BLE001 - metrics must never stall the drain
            log.warning("outbox metric emit failed outcome=%s", outcome, exc_info=True)

    def _observe_histogram(self, name: str, tenant_id: str, seconds: float) -> None:
        metrics = _cfg.current().metrics
        record = getattr(metrics, "record_histogram", None)
        if record is None:
            return
        try:
            record(name, seconds, {"tenant_id": tenant_id})
        except Exception:  # noqa: BLE001 - metrics must never stall the drain
            log.warning("outbox histogram record failed name=%s", name, exc_info=True)

    async def _run_with_lease(self, row_id: str, work: Awaitable[None]) -> None:
        """Await *work* while the row's lease is renewed in the background.

        A handler that outlives the lock window would otherwise lose its row
        to another worker, which dispatches it a second time.
        """
        heartbeat = asyncio.create_task(self._heartbeat(row_id))
        try:
            await work
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

    async def _heartbeat(self, row_id: str) -> None:
        """Renew the lease every third of the lock window until cancelled."""
        interval = self._lock_window_seconds / 3
        while True:
            await asyncio.sleep(interval)
            try:
                await self._renew_lease(row_id)
            except Exception:  # noqa: BLE001 - a missed renewal must not kill the dispatch
                log.warning("lease_renew_failed id=%s", row_id, exc_info=True)

    async def _renew_lease(self, row_id: str) -> None:
        until = datetime.now(UTC) + timedelta(seconds=self._lock_window_seconds)
        sql = (
            "UPDATE " + self._table
            + " SET locked_until = $1 WHERE id = $2 AND status = 'in_flight'"
        )
        if self._sqlite_compat:
            await self._exec(sql, until.isoformat(), row_id)
        else:
            await self._exec(sql, until, row_id)

    async def _mark_dispatched(self, row_id: str) -> None:
        sql = (
            "UPDATE " + self._table
            + " SET status = 'dispatched', locked_until = NULL, last_error = NULL"
            + " WHERE id = $1"
        )
        await self._exec(sql, row_id)

    async def _mark_for_retry(self, row_id: str, retries: int, *, last_error: str, backoff_seconds: int = 0) -> None:
        next_at = None
        if backoff_seconds > 0:
            next_at = (datetime.now(UTC) + timedelta(seconds=backoff_seconds))
        sql = (
            "UPDATE " + self._table
            + " SET status = 'pending', retries = $1, locked_until = $2, last_error = $3"
            + " WHERE id = $4"
        )
        # audit-2026 OB-04: byte-budget UTF-8 truncation; never mid-codepoint.
        if self._sqlite_compat:
            await self._exec(sql, retries, next_at.isoformat() if next_at else None, _truncate_utf8(last_error, 2000), row_id)
        else:
            await self._exec(sql, retries, next_at, _truncate_utf8(last_error, 2000), row_id)

    async def _release_rows(self, row_ids: list[str]) -> None:
        sql = (
            "UPDATE " + self._table
            + " SET status = 'pending', locked_until = NULL"
            + " WHERE id = $1 AND status = 'in_flight'"
        )
        for row_id in row_ids:
            await self._exec(sql, row_id)

    async def _mark_dead(self, row_id: str, *, last_error: str) -> None:
        sql = (
            "UPDATE " + self._table
            + " SET status = 'dead', locked_until = NULL, last_error = $1"
            + " WHERE id = $2"
        )
        # audit-2026 OB-04: byte-budget UTF-8 truncation; never mid-codepoint.
        await self._exec(sql, _truncate_utf8(last_error, 2000), row_id)

    # ------------------------------------------------------------------
    # Internal: DB helpers
    # ------------------------------------------------------------------

    async def _exec(self, sql: str, *args: Any) -> None:
        """Execute *sql* with positional args.

        In SQLite compat mode we replace $N markers with ? before dispatch.
        """
        if self._sqlite_compat:
            sql = _pg_to_sqlite(sql)
            cursor = await self._conn.execute(sql, args)
            await self._conn.commit()
            await cursor.close()
        else:
            await self._conn.execute(sql, *args)

    async def _fetchall(self, sql: str, *args: Any) -> list[Any]:
        if self._sqlite_compat:
            sql = _pg_to_sqlite(sql)
            cursor = await self._conn.execute(sql, args)
            rows = await cursor.fetchall()
            await cursor.close()
            return rows
        return await self._conn.fetch(sql, *args)

    def _parse_row(self, raw: Any) -> OutboxRow:
        """Parse a DB row (tuple or mapping) into ``OutboxRow``."""
        if isinstance(raw, (tuple, list)):
            row_id, kind, tenant_id, body_raw, retries, created_raw, correlation_id, dedupe_key = raw
        else:
            row_id = raw["id"]
            kind = raw["kind"]
            tenant_id = raw["tenant_id"]
            body_raw = raw["body"]
            retries = raw["retries"]
            created_raw = raw["created_at"]
            correlation_id = raw.get("correlation_id")
            dedupe_key = raw.get("dedupe_key")

        body: dict[str, Any] = body_raw if isinstance(body_raw, dict) else json.loads(body_raw or "{}")
        created_at = _parse_dt(created_raw)

        return OutboxRow(
            id=row_id,
            kind=kind,
            tenant_id=tenant_id,
            body=body,
            retries=int(retries or 0),
            created_at=created_at,
            correlation_id=correlation_id,
            dedupe_key=dedupe_key,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return _ensure_aware(value)
    s = str(value).replace(" ", "T")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = datetime.now(UTC)
    return _ensure_aware(dt)


def _pg_to_sqlite(sql: str) -> str:
    """Replace PostgreSQL $N placeholders with SQLite ``?`` markers."""
    return re.sub(r"\$\d+", "?", sql)


# ---------------------------------------------------------------------------
# audit-2026 E-42 / OB-03: connection-lost detection for run_loop reconnect
# ---------------------------------------------------------------------------

# Pattern-match against type names so we don't import the asyncpg / aiosqlite
# packages just to inspect their exception trees. This keeps the worker
# usable in environments where the unused driver isn't installed.
_RECONNECT_TYPE_NAMES = frozenset(
    {
        # asyncpg connection-state errors
        "ConnectionDoesNotExistError",
        "ConnectionFailureError",
        "InterfaceError",
        "PostgresConnectionError",
        # generic socket-level
        "ConnectionResetError",
        "ConnectionRefusedError",
        "ConnectionAbortedError",
        "BrokenPipeError",
        "TimeoutError",
        "OSError",
    }
)

# Phrases on the exception message that indicate a recoverable connection
# loss for SQLite / generic DB-API errors. We require the full phrase rather
# than a bare keyword so unrelated messages that happen to contain the word
# "connection" don't trigger reconnect (e.g. "not a connection issue").
_RECONNECT_MESSAGE_HINTS = (
    "connection reset",
    "connection refused",
    "connection closed",
    "connection lost",
    "connection aborted",
    "broken pipe",
    "server closed",
    "server disconnected",
    "database is locked",
    "no connection",
    "lost connection",
    "disconnected",
)


def _is_connection_lost(exc: BaseException) -> bool:
    """Heuristic: does *exc* look like a recoverable connection-loss?

    The driver-specific exception tree is matched by class name to avoid an
    import dependency on asyncpg/aiosqlite. Falls back to a phrase match on
    the exception message for generic DB-API errors. Phrases (not bare words)
    keep the detector from misfiring on unrelated messages.
    """

    if isinstance(exc, OSError):
        return True
    if type(exc).__name__ in _RECONNECT_TYPE_NAMES:
        return True
    msg = str(exc).lower()
    return any(hint in msg for hint in _RECONNECT_MESSAGE_HINTS)


__all__ = [
    "DbConnection",
    "DrainResult",
    "DrainWorker",
    "DrainWorkerHealth",
    "OutboxRow",
    "OutboxStatus",
]
