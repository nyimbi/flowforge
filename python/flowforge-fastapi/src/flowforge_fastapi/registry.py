"""In-memory registries used by the adapter.

Two adapter-local registries:

* :class:`WorkflowDefRegistry` — maps ``def_key`` (and optional version)
  to a parsed :class:`flowforge.dsl.WorkflowDef`. Hosts register their
  workflows on startup.
* :class:`InstanceStore` — wraps :class:`flowforge.engine.InMemorySnapshotStore`
  and adds an instance->def_key index so the runtime router can resolve
  the right def when handling ``POST /instances/{id}/events`` without
  re-walking the registry.

Both registries are process-local; in the UMS host they are intended to
be replaced by SQL-backed adapters in :mod:`flowforge_sqlalchemy`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flowforge.dsl import WorkflowDef
from flowforge.engine import InMemorySnapshotStore, Instance


def _version_sort_key(version: str) -> tuple[tuple[int, int | str], ...]:
	"""Return a stable numeric-aware sort key for definition versions."""

	parts: list[tuple[int, int | str]] = []
	for token in re.findall(r"\d+|[A-Za-z]+|[^A-Za-z0-9]+", version):
		if token.isdigit():
			parts.append((0, int(token)))
		elif token.isalpha():
			parts.append((1, token.lower()))  # pragma: no cover
		else:  # pragma: no cover
			parts.append((2, token))
	return tuple(parts)


class WorkflowDefRegistry:
	"""In-memory ``{def_key: {version: WorkflowDef}}`` lookup."""

	def __init__(self) -> None:
		self._by_key: dict[str, dict[str, WorkflowDef]] = {}

	def register(self, wd: WorkflowDef) -> None:
		"""Register *wd*; later registrations under same (key, version) overwrite."""

		self._by_key.setdefault(wd.key, {})[wd.version] = wd

	def get(self, key: str, version: str | None = None) -> WorkflowDef:
		"""Return the WorkflowDef for *key*; latest version if not specified."""

		bucket = self._by_key.get(key)
		if not bucket:
			raise KeyError(f"unknown workflow def: {key!r}")
		if version is not None:
			wd = bucket.get(version)
			if wd is None:
				raise KeyError(f"unknown version {version!r} for {key!r}")
			return wd
		latest = max(bucket.keys(), key=_version_sort_key)
		return bucket[latest]

	def list(self) -> list[dict[str, Any]]:
		"""Return a JSON-friendly summary used by the designer router."""

		out: list[dict[str, Any]] = []
		for key, versions in sorted(self._by_key.items()):
			for ver, wd in sorted(versions.items()):
				out.append(
					{
						"key": key,
						"version": ver,
						"subject_kind": wd.subject_kind,
						"initial_state": wd.initial_state,
						"states": [s.name for s in wd.states],
					}
				)
		return out

	def clear(self) -> None:
		self._by_key.clear()


class FileWorkflowDefRegistry(WorkflowDefRegistry):
	"""Workflow definition registry persisted as JSON files under a directory."""

	def __init__(self, root: str | Path) -> None:
		super().__init__()
		self.root = Path(root)
		self.root.mkdir(parents=True, exist_ok=True)
		self.reload()

	def reload(self) -> None:
		"""Reload all persisted definitions from disk."""

		super().clear()
		for path in sorted(self.root.glob("*/*.json")):
			data = json.loads(path.read_text(encoding="utf-8"))
			super().register(WorkflowDef.model_validate(data))

	def register(self, wd: WorkflowDef) -> None:
		"""Register and durably persist *wd*."""

		super().register(wd)
		path = self._path_for(wd.key, wd.version)
		path.parent.mkdir(parents=True, exist_ok=True)
		tmp = path.with_suffix(path.suffix + ".tmp")
		tmp.write_text(
			wd.model_dump_json(exclude_none=True, indent=2) + "\n",
			encoding="utf-8",
		)
		tmp.replace(path)

	def _path_for(self, key: str, version: str) -> Path:
		return self.root / quote(key, safe="") / f"{quote(version, safe='')}.json"


class InstanceStore:
	"""Snapshot store + per-instance metadata used by the runtime router."""

	def __init__(self) -> None:
		self._snapshots = InMemorySnapshotStore()
		self._meta: dict[str, dict[str, str]] = {}

	@property
	def snapshots(self) -> InMemorySnapshotStore:
		return self._snapshots

	async def put(self, instance: Instance, *, tenant_id: str = "default") -> None:
		await self._snapshots.put(instance)
		self._meta[instance.id] = {
			"def_key": instance.def_key,
			"def_version": instance.def_version,
			"tenant_id": tenant_id,
		}

	async def create_instance(
		self,
		instance: Instance,
		*,
		workflow_def: WorkflowDef,
		tenant_id: str = "default",
	) -> None:
		"""Persist a newly-created runtime instance.

		``workflow_def`` is accepted for parity with durable adapters that
		must also persist definition metadata into their instance rows.
		"""

		_ = workflow_def
		await self.put(instance, tenant_id=tenant_id)

	async def get(self, instance_id: str) -> Instance | None:
		return await self._snapshots.get(instance_id)

	async def get_for_tenant(self, instance_id: str, *, tenant_id: str) -> Instance | None:
		row = self._meta.get(instance_id)
		if row is None or row.get("tenant_id") != tenant_id:
			return None
		return await self._snapshots.get(instance_id)

	def def_for(self, instance_id: str) -> tuple[str, str] | None:
		row = self._meta.get(instance_id)
		if row is None:
			return None
		return row["def_key"], row["def_version"]

	def clear(self) -> None:
		self._snapshots = InMemorySnapshotStore()
		self._meta.clear()


@dataclass(frozen=True)
class IdempotencyClaim:
	"""Result of claiming a runtime ``Idempotency-Key``."""

	kind: str
	response_status: int | None = None
	response_body: dict[str, Any] | None = None


class IdempotencyStore:
	"""Process-local idempotency table used by the FastAPI runtime router.

	P1-6/P2-12: this store is in-memory and per-process. It provides replay
	semantics only within a single worker process and loses state on restart.
	Multi-worker deployments MUST supply a durable shared IdempotencyStore
	(e.g. DB/Redis-backed) wired into mount_routers(); do not rely on this
	default for production idempotency guarantees. A durable SQLAlchemy
	implementation is available as
	``flowforge_sqlalchemy.idempotency_store.SqlAlchemyIdempotencyStore``.
	"""

	durable: bool = False

	def __init__(self) -> None:
		self._rows: dict[tuple[str, str], dict[str, Any]] = {}

	async def claim(
		self,
		*,
		tenant_id: str,
		idempotency_key: str,
		request_fingerprint: str,
	) -> IdempotencyClaim:
		"""Reserve or replay an idempotency key for a tenant."""

		assert tenant_id, "tenant_id required"
		assert idempotency_key, "idempotency_key required"
		key = (tenant_id, idempotency_key)
		row = self._rows.get(key)
		if row is None:
			self._rows[key] = {
				"request_fingerprint": request_fingerprint,
				"response_status": None,
				"response_body": None,
				"in_flight": True,
			}
			return IdempotencyClaim(kind="miss")
		if row["request_fingerprint"] != request_fingerprint or row["in_flight"]:
			return IdempotencyClaim(kind="conflict")
		return IdempotencyClaim(
			kind="replay",
			response_status=int(row["response_status"]),
			response_body=dict(row["response_body"]),
		)

	async def record(
		self,
		*,
		tenant_id: str,
		idempotency_key: str,
		request_fingerprint: str,
		response_status: int,
		response_body: dict[str, Any],
	) -> None:
		"""Store the completed response for later replay."""

		assert tenant_id, "tenant_id required"
		assert idempotency_key, "idempotency_key required"
		self._rows[(tenant_id, idempotency_key)] = {
			"request_fingerprint": request_fingerprint,
			"response_status": response_status,
			"response_body": dict(response_body),
			"in_flight": False,
		}

	def clear(self) -> None:
		self._rows.clear()


# Module-level singletons. Tests reset them via :func:`reset_state`.
_registry = WorkflowDefRegistry()
_instance_store = InstanceStore()
_idempotency_store = IdempotencyStore()


def get_registry() -> WorkflowDefRegistry:
	"""Return the module-level singleton :class:`WorkflowDefRegistry`."""

	return _registry


def get_instance_store() -> InstanceStore:
	"""Return the module-level singleton :class:`InstanceStore`."""

	return _instance_store


def get_idempotency_store() -> IdempotencyStore:  # pragma: no cover
	"""Return the module-level singleton :class:`IdempotencyStore`."""

	return _idempotency_store


def reset_state() -> None:
	"""Reset both module-level singletons. Use in test fixtures."""

	_registry.clear()
	_instance_store.clear()
	_idempotency_store.clear()


__all__ = [
	"FileWorkflowDefRegistry",
	"IdempotencyClaim",
	"IdempotencyStore",
	"InstanceStore",
	"WorkflowDefRegistry",
	"get_idempotency_store",
	"get_instance_store",
	"get_registry",
	"reset_state",
]
