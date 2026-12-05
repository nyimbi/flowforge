"""Task inbox port (M2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

TaskStatus = Literal["open", "claimed", "completed", "cancelled"]


@dataclass(frozen=True)
class HumanTaskSpec:
	instance_id: str
	tenant_id: str
	def_key: str
	state: str
	seq: int
	title: str
	form_spec_id: str | None
	allowed_events: list[str]
	form_values: dict[str, Any]
	due_at: datetime | None
	candidate_ids: list[str]


@dataclass(frozen=True)
class HumanTaskView:
	id: str
	tenant_id: str
	instance_id: str
	state: str
	title: str
	status: TaskStatus
	assignee_id: str | None
	priority: int
	due_at: datetime | None
	version: int
	allowed_events: list[str]
	form_spec_id: str | None
	candidates_truncated: bool


class TaskNotFound(LookupError):
	pass


class TaskConflict(RuntimeError):
	pass


class TaskNotAllowed(PermissionError):
	pass


@dataclass
class FieldError:
	field: str
	code: str
	message: str


class TaskInvalid(ValueError):
	def __init__(self, errors: list[FieldError] | None = None):
		super().__init__("invalid task")
		self.errors: list[FieldError] = errors or []


class TaskInboxPort(Protocol):
	async def create(self, spec: HumanTaskSpec, *, now: datetime) -> str: ...
	async def claim(self, *, task_id: str, tenant_id: str, principal_id: str, expected_version: int, now: datetime) -> HumanTaskView: ...
	async def release(self, *, task_id: str, tenant_id: str, principal_id: str, now: datetime) -> HumanTaskView: ...
	async def reassign(self, *, task_id: str, tenant_id: str, to_principal_id: str, now: datetime) -> HumanTaskView: ...
	async def delegate(self, *, task_id: str, tenant_id: str, from_principal_id: str, to_principal_id: str, until: datetime, now: datetime) -> None: ...
	async def complete(self, *, task_id: str, tenant_id: str, principal_id: str, decision: str, values: dict[str, Any], now: datetime) -> HumanTaskView: ...
	async def cancel(self, *, instance_id: str, state: str, seq: int, now: datetime) -> int: ...
	async def list(self, *, tenant_id: str, principal_id: str, scope: str, status: TaskStatus, limit: int, cursor: str | None) -> tuple[list[HumanTaskView], str | None]: ...
