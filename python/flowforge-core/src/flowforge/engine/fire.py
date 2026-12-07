"""Two-phase fire algorithm.

Phase 1 (plan): for the given (instance, event), enumerate candidate
transitions whose ``from_state`` matches, run their guards in priority
order, return the highest-priority match plus a planned-effect list.

Phase 2 (commit): apply effects to the in-memory instance, append to the
saga ledger when ``compensate`` effects fire, and collect audit events
plus outbox envelopes for ``notify`` / signal effects.

The direct engine path does NOT do durable storage. With the default
``dispatch_ports=True`` it also calls :mod:`flowforge.config` audit and
outbox ports after in-memory mutation; hosts must treat that immediate
port-dispatch path as non-atomic unless the configured ports are
transactional enqueue adapters. Critical SQLAlchemy hosts should use
``SqlAlchemySnapshotStore.fire_and_commit(...)``, which invokes
``fire(..., dispatch_ports=False)`` and persists state, event log, audit
rows, and outbox rows in one database transaction.

E-32 / audit-fix-plan §4.1 (C-01, C-04): fire is per-instance serialised
and rolls back the Instance snapshot if outbox or audit dispatch raises.
See :class:`ConcurrentFireRejected` and :class:`OutboxDispatchError` for
the direct-dispatch failure surfaces.
"""

from __future__ import annotations
from datetime import datetime, timedelta, timezone

import copy
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

_log = logging.getLogger(__name__)

from .. import config
from .._uuid7 import uuid7str
from ..dsl import Effect, State, Transition, WorkflowDef
from . import _fork as _fork_mod
from .map_items import record_map_item_result
from .dynamic_fork import _resolve_path
from .timers import begin_timer, timer_due
from .tokens import Token, TokenSet
from ..expr import EvaluationError, evaluate
from ..ports.metrics import FIRE_DURATION_HISTOGRAM
from ..ports.types import (
	AuditEvent,
	ExecutionContext,
	OutboxEnvelope,
	Principal,
)


# ---------------------------------------------------------------------------
# E-32 / C-04: per-instance serialisation gate.
# ---------------------------------------------------------------------------
#
# A plain ``set`` is sufficient to serialise concurrent ``fire()`` calls
# against the same ``instance.id`` because the asyncio event loop is
# single-threaded: the check + add cannot interleave with another
# coroutine until we ``await`` something. We add the id BEFORE the first
# await of the function. Losing concurrent fires raise
# :class:`ConcurrentFireRejected` immediately, satisfying the C-04
# acceptance criterion ("exactly 1 transition; others raise").
_FIRING_INSTANCES: set[str] = set()


class ConcurrentFireRejected(RuntimeError):
	"""A second ``fire()`` was attempted while one is already in flight
	for the same ``instance.id``.

	Audit-fix-plan §4.1 C-04 acceptance criterion.
	"""

	def __init__(self, instance_id: str) -> None:
		super().__init__(
			f"fire(instance_id={instance_id!r}) rejected: another fire is in flight",
		)
		self.instance_id = instance_id


class GuardEvaluationError(RuntimeError):
	"""A transition guard expression failed to evaluate.

	Audit-fix-plan §4.2 C-03 acceptance criterion. Replaces the previous
	``except EvaluationError: return False`` swallow which masked DSL
	authoring bugs as silent no-match results.
	"""

	def __init__(self, transition_id: str, expr: Any) -> None:
		super().__init__(
			f"guard evaluation failed for transition {transition_id!r}: expr={expr!r}",
		)
		self.transition_id = transition_id
		self.expr = expr


class InvalidTargetError(ValueError):
	"""A `set` effect target is malformed (empty or no dotted path beyond
	the optional namespace prefix).

	Audit-fix-plan §4.2 C-08 acceptance criterion. ``"context"`` alone or
	``""`` would previously have written the entire instance context as a
	single root replacement; now they raise.
	"""

	def __init__(self, target: str) -> None:
		super().__init__(
			f"invalid set target {target!r}: needs a non-empty dotted path "
			"(optionally prefixed with 'context.')"
		)
		self.target = target


class OutboxDispatchError(RuntimeError):
	"""Outbox dispatch failed during a fire; the Instance has been rolled
	back to its pre-fire snapshot.

	The original transport-layer exception is chained as ``__cause__``.

	If the transition audit row was already recorded before the outbox
	failure, the engine attempts to append a rollback audit row so the
	audit chain reflects the restored state instead of claiming an
	unqualified transition.

	Audit-fix-plan §4.1 C-01 acceptance criterion.
	"""

	def __init__(self, instance_id: str, envelope_kind: str | None = None) -> None:
		msg = f"outbox dispatch failed during fire(instance_id={instance_id!r})"
		if envelope_kind:
			msg += f"; envelope.kind={envelope_kind!r}"
		super().__init__(msg)
		self.instance_id = instance_id
		self.envelope_kind = envelope_kind


@dataclass
class Instance:
	"""In-memory state of one workflow instance."""

	id: str
	def_key: str
	def_version: str
	state: str
	context: dict[str, Any] = field(default_factory=dict)
	created_entities: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
	saga: list[dict[str, Any]] = field(default_factory=list)
	history: list[str] = field(default_factory=list)
	tokens: TokenSet = field(default_factory=TokenSet)
	# Monotonic transition counter (P2-10). Never decremented by compaction.
	seq: int = 0


@dataclass
class FireBlocked:
	reason: str
	event: str
	state: str
	available_events: list[str] = field(default_factory=list)
	gate_denials: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class FireResult:
	instance: Instance
	matched_transition_id: str | None
	planned_effects: list[Effect]
	new_state: str
	terminal: bool
	audit_events: list[AuditEvent] = field(default_factory=list)
	outbox_envelopes: list[OutboxEnvelope] = field(default_factory=list)
	blocked: FireBlocked | None = None
	duplicate: bool = False


def new_instance(
	wd: WorkflowDef,
	*,
	instance_id: str | None = None,
	initial_context: dict[str, Any] | None = None,
) -> Instance:
	"""Create a fresh Instance pinned to *wd*."""

	# E-39 / C-02: UUID7 ids are time-ordered → audit chain + B-tree
	# friendly. ``uuid7str`` is the project-wide convention (CLAUDE.md).
	return Instance(
		id=instance_id or uuid7str(),
		def_key=wd.key,
		def_version=wd.version,
		state=wd.initial_state,
		context=dict(initial_context or {}),
	)


def _match_transitions(wd: WorkflowDef, instance: Instance, event: str) -> list[Transition]:
	candidates = [t for t in wd.transitions if t.from_state == instance.state and t.event == event]
	# Highest priority first; on ties the validator already complains.
	candidates.sort(key=lambda t: -t.priority)
	return candidates


def _match_transitions_for_token(wd: WorkflowDef, token: "Token", event: str) -> list[Transition]:
	"""Match transitions from the token's current state (E-80)."""
	candidates = [t for t in wd.transitions if t.from_state == token.state and t.event == event]
	candidates.sort(key=lambda t: -t.priority)
	return candidates


def _guards_pass(transition: Transition, ctx: dict[str, Any]) -> bool:
	"""Evaluate every guard against *ctx*; return True iff all are truthy.

	E-39 / C-03: a guard whose expression *fails to evaluate* (unknown op,
	bad shape, inner exception) raises :class:`GuardEvaluationError` so
	authoring bugs surface instead of silently shadowing as no-match.
	A guard that successfully evaluates to a falsy value still returns
	False — that is the legitimate "guard didn't match" path.
	"""

	for g in transition.guards:
		try:
			result = evaluate(g.expr, ctx, strict_ops=True)
		except EvaluationError as exc:
			raise GuardEvaluationError(transition.id, g.expr) from exc
		if not bool(result):
			return False
	return True


def _blocked_audits(
	wd: WorkflowDef,
	instance: Instance,
	blocked: FireBlocked,
	*,
	tenant_id: str,
	principal: Principal | None,
) -> list[AuditEvent]:
	"""One audit event recording why a fire did not apply.

	Hosts persist it so denials can be queried. Payload values are plain
	JSON types from the blocked result.
	"""
	return [
		AuditEvent(
			kind=f"wf.{wd.key}.blocked",
			subject_kind=wd.subject_kind,
			subject_id=instance.id,
			tenant_id=tenant_id,
			actor_user_id=principal.user_id if principal else None,
			payload={
				"event": blocked.event,
				"state": blocked.state,
				"reason": blocked.reason,
				"available_events": list(blocked.available_events),
				"gate_denials": list(blocked.gate_denials),
			},
		)
	]


def _execution_for(effect: Effect, ctx: dict[str, Any]) -> dict[str, Any] | None:
	"""Execution policy for one effect's envelope.

	The workflow-level ``execution`` block is the base. An effect's own
	``retry`` overrides the four fields it defines and leaves the rest
	(``timeout_seconds``, ``delay_seconds``) from the workflow block.
	"""
	policy: dict[str, Any] = dict(ctx.get("__execution__") or {})
	if effect.retry is not None:
		policy.update(effect.retry.model_dump(exclude_unset=True))
	return policy or None


def _timer_envelope(
    kind,
    *,
    instance,
    tenant_id,
    state,
    timer_kind,
    event,
    due_at,
):
    return OutboxEnvelope(
        kind=kind,
        tenant_id=tenant_id,
        body={
            "instance_id": instance.id,
            "tenant_id": tenant_id,
            "state": state,
            "seq": instance.seq,
            "kind": timer_kind,
            "event": event,
            "due_at": due_at.isoformat() if due_at is not None else None,
        },
        correlation_id=instance.id,
        dedupe_key=f"{kind}:{instance.id}:{state}:{timer_kind}:{instance.seq}",
    )


def _human_task_envelope(kind, *, instance, tenant_id, def_key, state, form_spec_id, allowed_events, due_at):
    from datetime import datetime as _dt
    return OutboxEnvelope(
        kind=kind,
        tenant_id=tenant_id,
        body={
            "instance_id": instance.id,
            "tenant_id": tenant_id,
            "def_key": def_key,
            "state": state,
            "seq": instance.seq,
            "form_spec_id": form_spec_id,
            "allowed_events": sorted(set(allowed_events)),
            "due_at": due_at.isoformat() if due_at is not None else None,
            "title": state,
        },
        correlation_id=instance.id,
        dedupe_key=f"{'htask' if kind == 'wf.human_task.create' else 'htask-cancel'}:{instance.id}:{instance.seq}:{state}",
    )


def _apply_effect(effect: Effect, instance: Instance, ctx: dict[str, Any]) -> tuple[list[AuditEvent], list[OutboxEnvelope]]:
	audits: list[AuditEvent] = []
	outboxes: list[OutboxEnvelope] = []

	if effect.kind == "create_entity":
		values = {
			k: evaluate(v, ctx, strict_ops=True)
			for k, v in (effect.values or {}).items()
		}
		# E-39 / C-02: time-ordered ids for entity rows.
		row = {**values, "id": uuid7str(), "status": values.get("status", "draft")}
		instance.created_entities.append((effect.entity or "<unknown>", row))
		audits.append(
			AuditEvent(
				kind=f"wf.{instance.def_key}.entity_created",
				subject_kind=effect.entity or "unknown",
				subject_id=row["id"],
				tenant_id=ctx.get("__tenant_id__", ""),
				actor_user_id=ctx.get("__actor__"),
				payload={"values": values},
			)
		)
	elif effect.kind == "set":
		target = effect.target or ""
		val = evaluate(effect.expr, ctx, strict_ops=True)
		_set_dotted(instance.context, target, val)
	elif effect.kind == "notify":
		notify_body: dict[str, Any] = {
			"template": effect.template,
			"instance_id": instance.id,
		}
		# Propagate JTBD provenance for observability dashboards (E-10).
		if ctx.get("__jtbd_id__") is not None:
			notify_body["jtbd_id"] = ctx["__jtbd_id__"]
		if ctx.get("__jtbd_version__") is not None:
			notify_body["jtbd_version"] = ctx["__jtbd_version__"]
		execution = _execution_for(effect, ctx)
		if execution is not None:
			notify_body["execution"] = execution
		if effect.retry is not None:
			notify_body["effect_retry"] = effect.retry.model_dump(exclude_unset=True)
		outboxes.append(
			OutboxEnvelope(
				kind="wf.notify",
				tenant_id=ctx.get("__tenant_id__", ""),
				body=notify_body,
				correlation_id=instance.id,
			)
		)
	elif effect.kind == "fork_items":
		items = evaluate(effect.expr, ctx, strict_ops=True) if effect.expr is not None else []
		if not isinstance(items, list):
			raise ValueError(f"fork_items expression must evaluate to list, got {type(items).__name__}")
		for idx, item in enumerate(items):
			body: dict[str, Any] = {
				"instance_id": instance.id,
				"index": idx,
				"total": len(items),
				"item": _json_safe(item),
				"target_state": effect.target,
			}
			if ctx.get("__jtbd_id__") is not None:
				body["jtbd_id"] = ctx["__jtbd_id__"]
			if ctx.get("__jtbd_version__") is not None:
				body["jtbd_version"] = ctx["__jtbd_version__"]
			execution = _execution_for(effect, ctx)
			if execution is not None:
				body["execution"] = execution
			if effect.retry is not None:
				body["effect_retry"] = effect.retry.model_dump(exclude_unset=True)
			outboxes.append(
				OutboxEnvelope(
					kind="wf.map_item",
					tenant_id=ctx.get("__tenant_id__", ""),
					body=body,
					correlation_id=instance.id,
				)
			)
		audits.append(
			AuditEvent(
				kind=f"wf.{instance.def_key}.map_fanout",
				subject_kind=instance.def_key,
				subject_id=instance.id,
				tenant_id=ctx.get("__tenant_id__", ""),
				actor_user_id=ctx.get("__actor__"),
				payload={"count": len(items), "target_state": effect.target},
			)
		)
	elif effect.kind == "audit":
		audits.append(
			AuditEvent(
				kind=str(effect.template or f"wf.{instance.def_key}.audit"),
				subject_kind=instance.def_key,
				subject_id=instance.id,
				tenant_id=ctx.get("__tenant_id__", ""),
				actor_user_id=ctx.get("__actor__"),
				payload={"context_snapshot": _json_safe(instance.context)},
			)
		)
	elif effect.kind == "compensate":
		instance.saga.append({"kind": effect.compensation_kind, "args": effect.values or {}})
	elif effect.kind == "emit_signal":
		signal_body: dict[str, Any] = {"signal": effect.signal, "instance_id": instance.id}
		execution = _execution_for(effect, ctx)
		if execution is not None:
			signal_body["execution"] = execution
		if effect.retry is not None:
			signal_body["effect_retry"] = effect.retry.model_dump(exclude_unset=True)
		outboxes.append(
			OutboxEnvelope(
				kind="wf.signal",
				tenant_id=ctx.get("__tenant_id__", ""),
				body=signal_body,
			)
		)
	elif effect.kind == "update_entity":
		# Engine does not own entity storage — host EntityAdapter handles
		# the actual update. Audit the intent only.
		audits.append(
			AuditEvent(
				kind=f"wf.{instance.def_key}.entity_update_requested",
				subject_kind=effect.entity or "unknown",
				subject_id=(
					str(evaluate(effect.target, ctx, strict_ops=True))
					if effect.target
					else "?"
				),
				tenant_id=ctx.get("__tenant_id__", ""),
				actor_user_id=ctx.get("__actor__"),
				payload={"values": effect.values or {}},
			)
		)
	elif effect.kind == "start_subworkflow":
		# Unit-level fire path: subworkflow dispatch is owned by
		# subworkflow.py / host adapter. Explicit no-op (not silent fallthrough).
		pass
	elif effect.kind == "http_call":
		# Core is I/O-free: record intent for a host outbox worker/adapter.
		body: dict[str, Any] = {
			"url": effect.url,
			"method": "POST",
			"instance_id": instance.id,
			"template": effect.template,
		}
		execution = _execution_for(effect, ctx)
		if execution is not None:
			body["execution"] = execution
		if effect.retry is not None:
			body["effect_retry"] = effect.retry.model_dump(exclude_unset=True)
		outboxes.append(
			OutboxEnvelope(
				kind="wf.http_call",
				tenant_id=ctx.get("__tenant_id__", ""),
				body=body,
				correlation_id=instance.id,
			)
		)
	elif effect.kind == "ai_call":
		call_id = f"ai:{instance.id}:{instance.seq}"
		instance.context["__ai_call_id__"] = call_id
		outboxes.append(
			OutboxEnvelope(
				kind="wf.ai.call",
				tenant_id=ctx.get("__tenant_id__", ""),
				body={
					"instance_id": instance.id,
					"def_key": instance.def_key,
					"state": instance.state,
					"seq": instance.seq,
					"call_id": call_id,
					"prompt": effect.template,
					"ai": effect.ai,
				},
				correlation_id=instance.id,
				dedupe_key=call_id,
			)
		)
	elif effect.kind == "hibernate":
		from .hibernate import HibernationRecord

		_now_effect = datetime.now(timezone.utc)
		_seconds = effect.hibernate_seconds or 0
		record = HibernationRecord(
			entered_at=_now_effect,
			wake_at=(_now_effect + timedelta(seconds=_seconds)) if _seconds > 0 else None,
			hibernate_seconds=_seconds,
		)
		instance.context["__hibernate__"] = {**record.to_dict(), "status": "waiting"}
		instance.history.append(f"hibernate:entered:{_now_effect.isoformat()}")
		audits.append(AuditEvent(
			kind="hibernate.armed", subject_kind="instance", subject_id=instance.id,
			tenant_id=ctx.get("__tenant_id__", ""),
			actor_user_id=ctx.get("__actor__"),
			payload={"hibernate_seconds": _seconds},
		))
		if _seconds > 0:
			outboxes.append(_timer_envelope(
				"wf.timer.armed", instance=instance,
				tenant_id=ctx.get("__tenant_id__", ""),
				state=instance.state, timer_kind="hibernate", event="wake",
				due_at=record.wake_at,
			))
	else:
		raise ValueError(f"unsupported effect kind {effect.kind!r}")
	return audits, outboxes


def _set_dotted(target: dict[str, Any], path: str, value: Any) -> None:
	"""Write *value* into *target* at the dotted *path*.

	E-39 / C-08: a path like ``""`` or ``"context"`` (no dotted suffix
	beyond the namespace) is invalid — those would previously have either
	silently no-op'd or written to the root. They now raise
	:class:`InvalidTargetError` so authoring bugs surface.
	"""

	parts = [p for p in path.split(".") if p]
	# Strip leading "context." — that's the engine namespace.
	if parts and parts[0] == "context":
		parts = parts[1:]
	if not parts:
		raise InvalidTargetError(path)
	cur = target
	for p in parts[:-1]:
		nxt = cur.get(p)
		if not isinstance(nxt, dict):
			nxt = {}
			cur[p] = nxt
		cur = nxt
	cur[parts[-1]] = value


# E-39 / C-05: explicit non-JSON marker keeps replay deterministic and
# distinguishes "I gave up serialising this" from "the user really meant
# the string repr".
_NON_JSON_MARKER = "__non_json__"


def _json_safe(obj: Any) -> Any:
	"""Return *obj* unchanged when JSON-serialisable; replace
	non-serialisable values (recursively) with an explicit marker
	``{"__non_json__": "<repr(obj)>"}``.

	E-39 / C-05 acceptance criterion: marker, not bare repr.
	"""

	try:
		json.dumps(obj)
		return obj
	except TypeError:
		# obj is itself non-serialisable — replace at this node.
		if isinstance(obj, dict):
			return {k: _json_safe(v) for k, v in obj.items()}
		if isinstance(obj, list):
			return [_json_safe(v) for v in obj]
		if isinstance(obj, tuple):
			return [_json_safe(v) for v in obj]
		return {_NON_JSON_MARKER: repr(obj)}


async def fire(
	wd: WorkflowDef,
	instance: Instance,
	event: str,
	*,
	payload: dict[str, Any] | None = None,
	principal: Principal | None = None,
	tenant_id: str = "default",
	jtbd_id: str | None = None,
	jtbd_version: str | None = None,
	dispatch_ports: bool = True,
	trace_id: str | None = None,
	token_id: str | None = None,  # E-80: if set, advance this token instead of primary state
	calendars: dict | None = None,
) -> FireResult:
	"""Plan + commit *event* against *instance* per *wd*.

	The engine builds an evaluator-context that puts the workflow's
	``context`` under the ``context`` key so DSL ``var`` expressions like
	``{"var": "context.intake.loss_amount"}`` resolve.

	``jtbd_id`` and ``jtbd_version`` are propagated into every audit event
	and outbox envelope produced during this fire (E-10). Tracing consumers
	use these to group events by originating JTBD spec. Pass ``None`` for
	workflows not originating from a JTBD bundle (backwards-compatible).

	When ``dispatch_ports`` is ``False``, the returned
	:class:`FireResult` still contains the audit events and outbox
	envelopes, but the engine does not call ``config.audit`` or
	``config.outbox``. Durable adapters use this mode to persist state,
	event log, audit rows, and transactional outbox rows in one database
	transaction.

	``token_id`` (E-80): when set, advance the named parallel-region token
	instead of the primary instance state. Requires ``FLOWFORGE_FORKS_ENABLED=1``.
	Raises :class:`~flowforge.engine._fork.TokenAlreadyConsumedError` if the
	token is not found. Raises :class:`~flowforge.engine._fork.RegionStillForkedError`
	on a primary fire when live tokens occupy the current state.
	"""

	# E-32 / C-04: per-instance serialisation. The check-and-add is a
	# single synchronous step, so two coroutines cannot both pass the
	# gate. The gate intentionally precedes the terminal fast path because
	# an in-flight fire mutates instance.state before audit/outbox dispatch;
	# a second caller must not bypass the gate by observing that temporary
	# terminal state.
	if instance.id in _FIRING_INSTANCES:
		from .. import config as _cfg_m
		_c = _cfg_m.current()
		if _c.metrics is not None:
			try:
				_c.metrics.emit("flowforge_engine_fire_rejected_concurrent_total", 1.0, {})
			except Exception as _exc:  # pragma: no cover
				_log.debug("metrics emit failed (fire_rejected_concurrent): %s", _exc)
		raise ConcurrentFireRejected(instance.id)
	_FIRING_INSTANCES.add(instance.id)
	try:
		# Terminal fast-path only applies to primary-state fires. A per-token
		# fire (token_id is not None) must reach _fire_locked so the token is
		# correctly advanced and consumed even when the primary state has already
		# reached a terminal — otherwise the token is stranded in the live set
		# and all_branches_joined() never fires (code-review finding C4).
		if token_id is None and (
			instance.state.startswith("terminal_") or _is_terminal(wd, instance.state)
		):
			return FireResult(instance, None, [], instance.state, terminal=True)

		_t0 = time.monotonic()
		_cfg = config.current()
		_span_attrs: dict[str, Any] = {
			"flowforge.tenant_id": tenant_id,
			"flowforge.event": event,
			"flowforge.state": instance.state,
			"flowforge.principal_user_id": principal.user_id if principal else "",
		}
		if jtbd_id:
			_span_attrs["flowforge.jtbd_id"] = jtbd_id
		try:
			if _cfg.tracing is not None:
				async with _cfg.tracing.start_span("flowforge.fire", attributes=_span_attrs) as _span:
					result = await _fire_locked(
						wd, instance, event,
						payload=payload, principal=principal, tenant_id=tenant_id,
						jtbd_id=jtbd_id, jtbd_version=jtbd_version,
						dispatch_ports=dispatch_ports, token_id=token_id, trace_id=trace_id,
						calendars=calendars,
					)
					_span.set_attribute("flowforge.state", result.new_state or "")  # pragma: no cover
			else:
				result = await _fire_locked(  # pragma: no cover
					wd, instance, event,
					payload=payload, principal=principal, tenant_id=tenant_id,
					jtbd_id=jtbd_id, jtbd_version=jtbd_version,
					dispatch_ports=dispatch_ports, token_id=token_id, trace_id=trace_id,
					calendars=calendars,
				)
			return result
		finally:
			_dur = time.monotonic() - _t0
			_m = config.current().metrics
			if _m is not None and hasattr(_m, "record_histogram"):
				try:
					_m.record_histogram(
						FIRE_DURATION_HISTOGRAM,
						_dur,
						{
							"event": event,
							"tenant_id": tenant_id,
							"def_key": wd.key,
							"state": result.new_state if "result" in locals() and result is not None else instance.state,
							"jtbd_id": jtbd_id or "",
							"jtbd_version": jtbd_version or "",
						},
					)
				except Exception as _exc:  # pragma: no cover
					_log.debug("metrics record_histogram failed (fire_duration): %s", _exc)  # pragma: no cover
	finally:
		_FIRING_INSTANCES.discard(instance.id)


async def _fire_locked(
	wd: WorkflowDef,
	instance: Instance,
	event: str,
	*,
	payload: dict[str, Any] | None,
	principal: Principal | None,
	tenant_id: str,
	jtbd_id: str | None,
	jtbd_version: str | None,
	dispatch_ports: bool,
	token_id: str | None = None,
	trace_id: str | None = None,
	calendars: dict | None = None,
) -> FireResult:
	"""Body of :func:`fire` after the per-instance gate has been claimed.

	Split out so the gate's `try / finally` is tight and the
	rollback-on-failure path is unambiguously distinct from the gate's
	cleanup.
	"""
	_now = datetime.now(timezone.utc)
	_run_started = time.monotonic()

	# U7-3: an ai_call state waits for ai_result/ai_failed only. Any other
	# event is refused even when a transition declares it, so a caller cannot
	# skip the model result. The host clears __ai_call_id__ after the result.
	_cur_state_def = next((st for st in wd.states if st.name == instance.state), None)
	if (
		_cur_state_def is not None
		and _cur_state_def.kind == "ai_call"
		and "__ai_call_id__" in instance.context
		and event not in ("ai_result", "ai_failed")
	):
		available = sorted({t.event for t in wd.transitions if t.from_state == instance.state})
		_blocked = FireBlocked(
			reason="awaiting_ai_result", event=event,
			state=instance.state, available_events=available,
		)
		return FireResult(
			instance, None, [], instance.state, terminal=False,
			blocked=_blocked,
			audit_events=_blocked_audits(wd, instance, _blocked, tenant_id=tenant_id, principal=principal),
		)

	# -----------------------------------------------------------------------
	# E-80: Per-token advance path.
	# When token_id is set, advance that parallel-branch token instead of the
	# primary instance state. Both the global feature flag AND the presence of
	# the token in the live set are required.
	# -----------------------------------------------------------------------
	if token_id is not None:
		from ._fork import consume_token, TokenAlreadyConsumedError, _has_token
		from .fork_config import forks_enabled
		if not forks_enabled():
			raise ValueError(
				"token_id requires parallel-fork support to be enabled. "
				"Set FLOWFORGE_FORKS_ENABLED=0 only to disable; "
				"forks are on by default in v0.3.0+."
			)
		if not _has_token(instance.tokens, token_id):
			_cfg = config.current()
			if _cfg.metrics is not None:
				try:
					_cfg.metrics.emit("flowforge_token_unknown_advance_total", 1.0, {})
				except Exception as _exc:  # pragma: no cover
					_log.debug("metrics emit failed (token_unknown_advance): %s", _exc)
			raise TokenAlreadyConsumedError(f"token {token_id!r} not found or already consumed")

		_token = next(t for t in instance.tokens.list() if t.id == token_id)

		candidates_tok = _match_transitions_for_token(wd, _token, event)
		chosen_t: Transition | None = None
		eval_ctx_tok = {
			"context": instance.context,
			"__tenant_id__": tenant_id,
			"__actor__": principal.user_id if principal else None,
			"event": {"name": event, "payload": payload or {}},
			"token": dict(_token.context),
		}
		for t in candidates_tok:
			if not _guards_pass(t, eval_ctx_tok):
				continue
			if t.gates:
				from .gates import GateNotSatisfiedError, PermissionDeniedError as GatePermissionDenied, evaluate_transition_gates
				try:
					await evaluate_transition_gates(
						t.gates,
						defn=wd,
						eval_ctx=eval_ctx_tok,
						config=config.current(),
						principal=principal,
						tenant_id=tenant_id,
						instance_id=instance.id,
					)
				except GatePermissionDenied:
					raise
				except GateNotSatisfiedError:
					continue
			chosen_t = t
			break

		if chosen_t is None:
			return FireResult(instance, None, [], instance.state, terminal=False)

		pre_snapshot = _snapshot_instance(instance)
		_from_state = _token.state
		_token.state = chosen_t.to_state

		audits: list[AuditEvent] = [
			AuditEvent(
				kind=f"wf.{wd.key}.token_advanced",
				subject_kind=wd.subject_kind,
				subject_id=instance.id,
				tenant_id=tenant_id,
				actor_user_id=principal.user_id if principal else None,
				payload={
					"token_id": token_id,
					"from_state": _from_state,
					"to_state": _token.state,
					"event": event,
				},
			)
		]

		outboxes: list[OutboxEnvelope] = []
		for effect in chosen_t.effects:
			a, o = _apply_effect(effect, instance, eval_ctx_tok)
			audits.extend(a)
			outboxes.extend(o)

		instance.history.append(f"token:{token_id}:({chosen_t.id}:{event})->{chosen_t.to_state}")
		instance.seq += 1

		# -----------------------------------------------------------------------
		# E-81: join barrier collapse.
		# If the token just landed on a parallel_join state, attempt to drain
		# the region. When ALL tokens have been consumed the instance's primary
		# state collapses to the join state and then advances synthetically
		# through the join's single outgoing transition.
		# -----------------------------------------------------------------------
		from ._fork import consume_token, all_branches_joined
		_new_token_state_def = next(
			(s for s in wd.states if s.name == _token.state), None
		)
		if _new_token_state_def is not None and _new_token_state_def.kind == "parallel_join":
			# Capture outstanding count BEFORE consuming this token so that
			# the metrics in the else-branch reflect the pre-consume count
			# (code-review finding C8: count_in_region is off-by-one after consume).
			_outstanding_before = instance.tokens.count_in_region(_token.region)

			# Record a parallel_map item's result at its index so the
			# aggregate is in item order, whatever order the branches finish.
			if "index" in _token.context:
				record_map_item_result(
					instance.context,
					map_key=_token.region,
					index=_token.context["index"],
					total=_token.context["total"],
					value=payload,
				)

			# Consume this token — removes it from the live set.
			consume_token(instance.tokens, token_id)

			if all_branches_joined(instance.tokens, _token.region):
				# All branches drained — collapse primary state to the join.
				instance.state = _new_token_state_def.name

				# Synthetic advance: pick the highest-priority outgoing
				# transition from the join state.
				_join_outgoing = [
					t for t in wd.transitions if t.from_state == instance.state
				]
				if _join_outgoing:
					_join_outgoing.sort(key=lambda t: -t.priority)
					_join_transition = _join_outgoing[0]
					instance.state = _join_transition.to_state
					instance.history.append(
						f"join_collapsed:({_join_transition.id})->{_join_transition.to_state}"
					)
					instance.seq += 1
					# Apply effects declared on the join→post-join transition
					# (code-review finding C3: effects were silently skipped).
					for _jfx in _join_transition.effects:
						_ja, _jo = _apply_effect(_jfx, instance, eval_ctx_tok)
						audits.extend(_ja)
						outboxes.extend(_jo)
					audits.append(
						AuditEvent(
							kind=f"wf.{wd.key}.join_collapsed",
							subject_kind=wd.subject_kind,
							subject_id=instance.id,
							tenant_id=tenant_id,
							actor_user_id=principal.user_id if principal else None,
							payload={
								"join_state": _new_token_state_def.name,
								"final_state": instance.state,
								"region": _token.region,
							},
						)
					)
			else:
				# Tokens still outstanding — emit observability counters using
				# the pre-consume count so the value reflects tokens outstanding
				# *before* this fire (code-review finding C8).
				_cfg2 = config.current()
				if _cfg2.metrics is not None:  # pragma: no branch
					try:
						_cfg2.metrics.emit(
							"flowforge_fork_join_timeout_total",
							float(_outstanding_before),
							{},
						)
					except Exception as _exc:  # pragma: no cover
						_log.debug("metrics emit failed (fork_join_timeout): %s", _exc)  # pragma: no cover
					try:
						_cfg2.metrics.emit(
							"flowforge_fork_orphan_tokens_total",
							float(_outstanding_before),
							{},
						)
					except Exception as _exc:  # pragma: no cover
						_log.debug("metrics emit failed (fork_orphan_tokens): %s", _exc)  # pragma: no cover

		# Take a post-mutation snapshot (after consume_token + join collapse) for
		# the dispatch-failure rollback. Using the pre-mutation pre_snapshot here
		# would restore a consumed token, allowing double-consume on retry
		# (code-review finding C5). With the post-mutation snapshot:
		#   - dispatch failure: token stays consumed, state stays at updated value
		#   - caller retry: _has_token returns False → TokenAlreadyConsumedError
		_post_mutation_snapshot = _snapshot_instance(instance)

		_enforce_run_timeout(wd, _run_started, instance, pre_snapshot)
		cfg = config.current()
		if dispatch_ports and cfg.audit is not None:  # pragma: no branch
			try:
				for evt in audits:
					await cfg.audit.record(evt)
			except Exception:
				_restore_instance(instance, _post_mutation_snapshot)
				raise
		if dispatch_ports and cfg.outbox is not None:  # pragma: no branch
			for env in outboxes:
				try:
					await cfg.outbox.dispatch(env)
				except Exception as e:
					_restore_instance(instance, _post_mutation_snapshot)
					# Mirror the primary-fire path: record a rollback audit row
					# so the audit chain reflects the restored state
					# (code-review finding C6).
					if cfg.audit is not None:  # pragma: no branch
						await _record_rollback_audit(
							cfg.audit,
							wd=wd,
							instance=instance,
							tenant_id=tenant_id,
							principal=principal,
							transition_id=chosen_t.id,
							from_state=_from_state,
							to_state=chosen_t.to_state,
							event=event,
							envelope_kind=env.kind,
							jtbd_id=None,
							jtbd_version=None,
						)
					raise OutboxDispatchError(instance.id, env.kind) from e

		terminal = _is_terminal(wd, instance.state)
		return FireResult(
			instance=instance,
			matched_transition_id=chosen_t.id,
			planned_effects=list(chosen_t.effects),
			new_state=instance.state,
			terminal=terminal,
			audit_events=audits,
			outbox_envelopes=outboxes,
		)

	# -----------------------------------------------------------------------
	# E-80: primary-state fire blocked while tokens occupy the current state.
	# -----------------------------------------------------------------------
	from ._fork import RegionStillForkedError
	# Block primary fire when ANY tokens are live — not just tokens whose
	# region matches the current primary state. After a join collapse,
	# instance.state is the post-join state, but outstanding branch tokens
	# still carry region=<fork-state-name>; count_in_region(instance.state)
	# would return 0 and silently allow an incorrect primary advance
	# (code-review finding C7).
	if instance.tokens.list():
		raise RegionStillForkedError(
			f"instance {instance.id!r}: primary fire blocked — "
			f"live parallel-region tokens exist; use fire(..., token_id=...) to advance branches"
		)

	_cur_def = next((s for s in wd.states if s.name == instance.state), None)
	if _cur_def is not None and _cur_def.kind == "timer" and not timer_due(instance):
		_timer_blocked = FireBlocked(
			reason="timer_pending",
			event=event,
			state=instance.state,
			available_events=sorted({t.event for t in wd.transitions if t.from_state == instance.state}),
		)
		return FireResult(
			instance,
			None,
			[],
			instance.state,
			terminal=False,
			audit_events=_blocked_audits(wd, instance, _timer_blocked, tenant_id=tenant_id, principal=principal),
			blocked=_timer_blocked,
		)

	# Hibernate: only the wake event may advance the instance. A scheduled
	# wake before its deadline is refused with a stable block reason.
	if (
		_cur_def is not None
		and _cur_def.kind == "hibernate"
		and "__hibernate__" in instance.context
	):
		from .hibernate import HibernationRecord

		record = HibernationRecord.from_dict(instance.context["__hibernate__"])
		too_early = record.wake_at is not None and _now < record.wake_at
		if event != "wake" or too_early:
			_hibernate_blocked = FireBlocked(
				reason="hibernate_pending", event=event,
				state=instance.state,
				available_events=sorted({t.event for t in wd.transitions if t.from_state == instance.state}),
			)
			return FireResult(
				instance, None, [], instance.state, terminal=False,
				audit_events=_blocked_audits(
					wd, instance, _hibernate_blocked, tenant_id=tenant_id, principal=principal,
				),
				blocked=_hibernate_blocked,
			)
		# Only the wake event reaches this point.
		instance.context["__hibernate__"]["status"] = "awake"
		instance.context["__hibernate__"]["woken_at"] = _now.isoformat()

	candidates = _match_transitions(wd, instance, event)
	chosen: Transition | None = None
	eval_ctx = {
		"context": instance.context,
		"__tenant_id__": tenant_id,
		"__actor__": principal.user_id if principal else None,
		"__jtbd_id__": jtbd_id,
		"__jtbd_version__": jtbd_version,
		"__execution__": (wd.execution.model_dump(mode="json") if wd.execution is not None else None),
		"event": {"name": event, "payload": payload or {}},
	}
	gate_denials: list[dict[str, Any]] = []
	guard_blocked = False
	for t in candidates:
		if not _guards_pass(t, eval_ctx):
			guard_blocked = True
			continue
		if t.gates:
			from .gates import GateNotSatisfiedError, PermissionDeniedError as GatePermissionDenied, evaluate_transition_gates
			try:
				await evaluate_transition_gates(
					t.gates,
					defn=wd,
					eval_ctx=eval_ctx,
					config=config.current(),
					principal=principal,
					tenant_id=tenant_id,
					instance_id=instance.id,
				)
			except GatePermissionDenied:
				raise
			except GateNotSatisfiedError as exc:
				gate_denials.append({"transition_id": t.id, "reason": str(exc)})
				continue
		chosen = t
		break

	if chosen is None:
		available = sorted({t.event for t in wd.transitions if t.from_state == instance.state})
		if not candidates:
			reason = _WAIT_BLOCK_REASONS.get(_cur_def.kind, "no_matching_transition") if _cur_def else "no_matching_transition"
		elif gate_denials:
			reason = "gate_blocked"
		elif guard_blocked:
			reason = "guard_blocked"
		else:
			reason = "no_matching_transition"  # pragma: no cover
		_blocked = FireBlocked(reason=reason, event=event, state=instance.state, available_events=available, gate_denials=gate_denials)
		return FireResult(
			instance,
			None,
			[],
			instance.state,
			terminal=False,  # pragma: no cover
			audit_events=_blocked_audits(wd, instance, _blocked, tenant_id=tenant_id, principal=principal),
			blocked=_blocked,
		)

	# E-32 / C-01: capture pre-mutation snapshot. Rollback restores all
	# Instance dataclass fields that fire() may have mutated.
	pre_snapshot = _snapshot_instance(instance)

	# Phase 2 (plan effects): build audit + outbox lists in memory; do
	# NOT yet dispatch.
	audits: list[AuditEvent] = []
	outboxes: list[OutboxEnvelope] = []
	for effect in chosen.effects:
		a, o = _apply_effect(effect, instance, eval_ctx)
		audits.extend(a)
		outboxes.extend(o)

	prev_state = instance.state
	if _cur_def is not None and _cur_def.kind == "manual_review":
		outboxes.append(_human_task_envelope(
			"wf.human_task.cancel", instance=instance, tenant_id=tenant_id,
			def_key=wd.key, state=prev_state, form_spec_id=_cur_def.form_spec_id,
			allowed_events=[], due_at=None,
		))
	if event in ("ai_result", "ai_failed"):
		instance.context.pop("__ai_call_id__", None)
	if _cur_def is not None and _cur_def.kind == "timer":
		outboxes.append(_timer_envelope(
			"wf.timer.cancelled",
			instance=instance,
			tenant_id=tenant_id,
			state=prev_state,
			timer_kind="timer",
			event="timer_elapsed",
			due_at=_now,
		))
	if _cur_def is not None and _cur_def.kind == "subworkflow" and SUBWORKFLOW_KEY in instance.context:
		instance.context[SUBWORKFLOW_KEY]["status"] = "complete"
		_close_policy = getattr(_cur_def, "subworkflow_close", "request_cancel")
		outboxes.append(
			OutboxEnvelope(
				kind="wf.subworkflow.close",
				tenant_id=tenant_id,
				body={
					"parent_instance_id": instance.id,
					"parent_state": prev_state,
					"policy": _close_policy,
				},
				correlation_id=instance.id,
				dedupe_key=f"sub:close:{instance.id}:{instance.seq}:{prev_state}",
			)
		)
		if _close_policy == "terminate":
			outboxes.append(
				OutboxEnvelope(
					kind="wf.subworkflow.cancel",
					tenant_id=tenant_id,
					body={"parent_instance_id": instance.id, "close_policy": _close_policy},
					correlation_id=instance.id,
				)
			)
	instance.state = chosen.to_state
	instance.history.append(f"{prev_state}-({chosen.id}:{event})->{chosen.to_state}")
	instance.seq += 1

	# E-79: parallel_fork dispatch (layered feature flag).
	# Both the global env-var AND the per-workflow manifest declaration must be
	# true — neither alone is sufficient. This keeps existing workflows safe when
	# the operator flips FLOWFORGE_FORKS_ENABLED=1 in v0.3.0.
	from .fork_config import forks_enabled, workflow_declares_fork
	from ._fork import make_fork_tokens
	_new_state_def = next((s for s in wd.states if s.name == instance.state), None)
	if _new_state_def is not None and _new_state_def.kind == "subworkflow":
		_timeout = getattr(_new_state_def, "subworkflow_timeout_seconds", None)
		if _timeout:
			outboxes.append(_timer_envelope(
				"wf.timer.armed",
				instance=instance,
				tenant_id=tenant_id,
				state=instance.state,
				timer_kind="subworkflow_timeout",
				event="subworkflow_timeout",
				due_at=_now + timedelta(seconds=_timeout),
			))
	if _new_state_def is not None and _new_state_def.kind == "manual_review":
		_allowed = sorted({t.event for t in wd.transitions if t.from_state == instance.state})
		_due = None
		_sla = getattr(_new_state_def, "sla", None)
		if _sla is not None and getattr(_sla, "breach_seconds", None):
			from datetime import timedelta as _td
			_due = _now + _td(seconds=_sla.breach_seconds)
		outboxes.append(_human_task_envelope(
			"wf.human_task.create", instance=instance, tenant_id=tenant_id,
			def_key=wd.key, state=instance.state,
			form_spec_id=_new_state_def.form_spec_id,
			allowed_events=_allowed, due_at=_due,
		))
	if (
		_new_state_def is not None
		and _new_state_def.kind == "parallel_fork"
		and forks_enabled()
		and workflow_declares_fork(wd.metadata)
	):
		# _ForkBranch protocol requires a `.to` attribute; Transition uses
		# `.to_state`.  Wrap with a lightweight adapter rather than mutating
		# the DSL model.
		class _BranchAdapter:
			__slots__ = ("to",)
			def __init__(self, to_state: str) -> None:
				self.to = to_state

		_outgoing = [t for t in wd.transitions if t.from_state == instance.state]
		_fork_tokens = make_fork_tokens(
			region=instance.state,
			branches=[_BranchAdapter(t.to_state) for t in _outgoing],
		)
		for _tok in _fork_tokens:
			instance.tokens.add(_tok)
		audits.insert(
			0,
			AuditEvent(
				kind=f"wf.{wd.key}.fork_dispatched",
				subject_kind=wd.subject_kind,
				subject_id=instance.id,
				tenant_id=tenant_id,
				actor_user_id=principal.user_id if principal else None,
				payload={
					"fork_state": instance.state,
					"token_ids": [t.id for t in _fork_tokens],
					"branch_count": len(_fork_tokens),
				},
			),
		)

	# Entry behaviour for the wait and fan-out state kinds. Failures here
	# happen after the state has moved, so restore the pre-fire snapshot.
	if _new_state_def is not None and _new_state_def.kind in ("parallel_map", "timer", "subworkflow", "hibernate"):
		try:
			if _new_state_def.kind == "parallel_map":
				_entry_audits, _entry_outboxes = _enter_map_state(
					wd, instance, _new_state_def,
					eval_ctx=eval_ctx, tenant_id=tenant_id, principal=principal,
				)
			elif _new_state_def.kind == "timer":
				begin_timer(instance, _new_state_def)
				_ts = getattr(_new_state_def, "timer_seconds", None) or 0
				_entry_audits, _entry_outboxes = [], [_timer_envelope(
					"wf.timer.armed",
					instance=instance,
					tenant_id=tenant_id,
					state=instance.state,
					timer_kind="timer",
					event="timer_elapsed",
					due_at=_now + timedelta(seconds=_ts),
				)]
			elif _new_state_def.kind == "hibernate":
				from .hibernate import begin_hibernate

				if "__hibernate__" not in instance.context:
					begin_hibernate(instance, _new_state_def, now=_now)
					instance.context["__hibernate__"]["status"] = "waiting"
				_seconds = getattr(_new_state_def, "hibernate_seconds", None) or 0
				_entry_audits, _entry_outboxes = [], ([_timer_envelope(
					"wf.timer.armed", instance=instance, tenant_id=tenant_id,
					state=instance.state, timer_kind="hibernate", event="wake",
					due_at=_now + timedelta(seconds=_seconds),
				)] if _seconds > 0 else [])
			else:
				_entry_audits, _entry_outboxes = [], _enter_subworkflow(
					wd, instance, _new_state_def, tenant_id=tenant_id,
					principal_id=principal.user_id if principal else None,
				)
		except Exception:
			_restore_instance(instance, pre_snapshot)
			raise
		audits.extend(_entry_audits)
		outboxes.extend(_entry_outboxes)

	# SLA arming (S-16). Business clocks use host-supplied calendars (U1-9);
	# fail closed before Phase 2 if the calendar is missing.
	if _new_state_def is not None and getattr(_new_state_def, "sla", None) is not None:
		_sla = _new_state_def.sla
		_breach = getattr(_sla, "breach_seconds", None)
		_clock = getattr(_sla, "clock", "calendar")
		_cal_key = getattr(_sla, "calendar_key", None)
		if _clock == "business":
			if _cal_key is None or calendars is None or _cal_key not in calendars:
				# Fail closed before any audit/outbox write (G-03).
				_restore_instance(instance, pre_snapshot)
				raise ValueError(f"calendar not provided: {_cal_key}")
			from .business_time import business_deadline
			_cal = calendars[_cal_key]
		else:
			_cal = None

		def _sla_due(seconds):
			if _cal is None:
				return _now + timedelta(seconds=seconds)
			return business_deadline(_now, seconds, _cal)

		if _breach:
			outboxes.append(_timer_envelope(
				"wf.timer.armed",
				instance=instance,
				tenant_id=tenant_id,
				state=instance.state,
				timer_kind="sla_breach",
				event="sla_breach",
				due_at=_sla_due(_breach),
			))
			_wp = getattr(_sla, "warn_pct", None)
			if _wp is not None:
				_warn = int(_breach * _wp // 100)
				outboxes.append(_timer_envelope(
					"wf.timer.armed",
					instance=instance,
					tenant_id=tenant_id,
					state=instance.state,
					timer_kind="sla_warn",
					event="sla_warn",
					due_at=_sla_due(_warn),
				))

	# Always audit the transition itself.  jtbd_id / jtbd_version are
	# included when present so dashboards can GROUP BY jtbd_id (E-10).
	transition_payload: dict[str, Any] = {
		"transition_id": chosen.id,
		"from_state": prev_state,
		"to_state": chosen.to_state,
		"event": event,
	}
	if jtbd_id is not None:
		transition_payload["jtbd_id"] = jtbd_id
	if jtbd_version is not None:
		transition_payload["jtbd_version"] = jtbd_version
	if trace_id is not None:
		transition_payload["trace_id"] = trace_id

	audits.insert(
		0,
		AuditEvent(
			kind=f"wf.{wd.key}.transitioned",
			subject_kind=wd.subject_kind,
			subject_id=instance.id,
			tenant_id=tenant_id,
			actor_user_id=principal.user_id if principal else None,
			payload=transition_payload,
		),
	)
	# Realtime source: the state change travels as an outbox row written with
	# the state, so every delivery path (HTTP, timers, SLA, signals) sends it.
	outboxes.append(
		OutboxEnvelope(
			kind="wf.state_changed",
			tenant_id=tenant_id,
			body={
				"instance_id": instance.id,
				"def_key": wd.key,
				"def_version": wd.version,
				"transition_id": chosen.id,
				"event": event,
				"from_state": prev_state,
				"to_state": chosen.to_state,
				"terminal": _is_terminal(wd, chosen.to_state),
				"seq": instance.seq,
				"actor_user_id": principal.user_id if principal else None,
				"trace_id": trace_id,
			},
			correlation_id=instance.id,
		),
	)

	# Direct port dispatch is intentionally retained for tests, demos, and
	# custom hosts. It is not a durable transaction boundary. Critical
	# SQLAlchemy hosts use SqlAlchemySnapshotStore.fire_and_commit(), which
	# calls fire(..., dispatch_ports=False) and writes audit/outbox rows in
	# the same database transaction as the snapshot/event log.
	_enforce_run_timeout(wd, _run_started, instance, pre_snapshot)
	cfg = config.current()
	if dispatch_ports and cfg.audit is not None:
		try:
			for evt in audits:
				await cfg.audit.record(evt)
		except Exception:
			_restore_instance(instance, pre_snapshot)
			raise

	_actor = principal.user_id if principal else None
	for env in outboxes:
		env.body.setdefault("actor_user_id", _actor)
		env.body.setdefault("trace_id", trace_id)

	if dispatch_ports and cfg.outbox is not None:
		for env in outboxes:
			try:
				await cfg.outbox.dispatch(env)
			except Exception as e:
				_restore_instance(instance, pre_snapshot)
				if cfg.audit is not None:
					await _record_rollback_audit(
						cfg.audit,
						wd=wd,
						instance=instance,
						tenant_id=tenant_id,
						principal=principal,
						transition_id=chosen.id,
						from_state=prev_state,
						to_state=chosen.to_state,
						event=event,
						envelope_kind=env.kind,
						jtbd_id=jtbd_id,
						jtbd_version=jtbd_version,
					)
				raise OutboxDispatchError(instance.id, env.kind) from e

	# FEAT-02: When entering a manual_review state, surface a task in the
	# TaskTrackerPort so operator dashboards see pending human work.
	if _new_state_def is not None and _new_state_def.kind == "manual_review":
		_task_cfg = config.current()
		if _task_cfg.tasks is not None:  # pragma: no branch
			try:
				await _task_cfg.tasks.create_task(
					kind="manual_review",
					ref=f"{wd.key}:{instance.id}",
					note=(
						f"State {instance.state!r} via event {event!r}. "
						+ (f"Actor: {principal.user_id!r}." if principal else "Actor: system.")
					),
				)
			except Exception as _exc:  # pragma: no cover
				_log.warning(  # pragma: no cover
					"TaskTrackerPort.create_task() failed for instance %r state %r: %s",
					instance.id, instance.state, _exc,
				)

	terminal = _is_terminal(wd, instance.state)
	return FireResult(
		instance=instance,
		matched_transition_id=chosen.id,
		planned_effects=list(chosen.effects),
		new_state=instance.state,
		terminal=terminal,
		audit_events=audits,
		outbox_envelopes=outboxes,
	)


SUBWORKFLOW_KEY = "__subworkflow__"
SUBWORKFLOW_COMPLETE_EVENT = "subworkflow_complete"

# Blocked-fire reason when a wait state has no transition for the event.
_WAIT_BLOCK_REASONS = {
	"timer": "awaiting_timer",
	"signal_wait": "awaiting_signal",
	"subworkflow": "awaiting_subworkflow",
	"ai_call": "awaiting_ai_result",
	"hibernate": "hibernate_pending",
}


def _enter_map_state(
	wd: WorkflowDef,
	instance: Instance,
	state_def: State,
	*,
	eval_ctx: dict[str, Any],
	tenant_id: str,
	principal: Principal | None,
) -> tuple[list[AuditEvent], list[OutboxEnvelope]]:
	"""Fan out one token per item when a ``parallel_map`` state is entered.

	The state's single outgoing transition is the branch template: each
	token starts at its ``to_state``. Items are resolved from the instance
	context. An empty list skips the branches and runs the join's outgoing
	transition at once.
	"""
	from .fork_config import forks_enabled

	if not forks_enabled():
		raise ValueError(
			f"parallel_map state {state_def.name!r} requires parallel-fork support; "
			"unset FLOWFORGE_FORKS_ENABLED=0 to use it"
		)
	items = _resolve_path(instance.context, state_def.fork_items_expr or "")
	if items is None:
		items = []
	if not isinstance(items, list):
		raise ValueError(
			f"parallel_map state {state_def.name!r}: fork_items_expr resolved to "
			f"{type(items).__name__}, expected list"
		)

	(branch,) = [t for t in wd.transitions if t.from_state == state_def.name]
	total = len(items)
	tokens = [
		Token(
			id=_fork_mod._uuid_factory(),
			region=state_def.name,
			state=branch.to_state,
			context={"index": i, "item": item, "total": total},
		)
		for i, item in enumerate(items)
	]
	audits = [
		AuditEvent(
			kind=f"wf.{wd.key}.map_dispatched",
			subject_kind=wd.subject_kind,
			subject_id=instance.id,
			tenant_id=tenant_id,
			actor_user_id=principal.user_id if principal else None,
			payload={
				"map_state": state_def.name,
				"token_ids": [t.id for t in tokens],
				"item_count": total,
			},
		)
	]
	outboxes: list[OutboxEnvelope] = []

	if total == 0:
		join_state = next(t.to_state for t in wd.transitions if t.from_state == branch.to_state)
		instance.state = join_state
		instance.history.append(f"map_empty:{state_def.name}->{join_state}")
		instance.seq += 1
		# The validator requires every parallel_join to have an outgoing transition.
		after_join = max(
			(t for t in wd.transitions if t.from_state == join_state),
			key=lambda t: t.priority,
		)
		instance.state = after_join.to_state
		instance.history.append(f"join_collapsed:({after_join.id})->{after_join.to_state}")
		instance.seq += 1
		for effect in after_join.effects:
			a, o = _apply_effect(effect, instance, eval_ctx)
			audits.extend(a)
			outboxes.extend(o)
	else:
		for tok in tokens:
			instance.tokens.add(tok)
	return audits, outboxes


def _enter_subworkflow(
	wd: WorkflowDef,
	instance: Instance,
	state_def: State,
	*,
	tenant_id: str,
	principal_id: str | None = None,
) -> list[OutboxEnvelope]:
	"""Record the running child and request its start from the host.

	The engine does not create the child: the host owns definition lookup
	and child storage. The host fires ``subworkflow_complete`` on the parent
	when the child reaches a terminal state.
	"""
	# Depth limit (W-07): count existing subworkflow links in context
	from .subworkflow_mapping import apply_input

	_principal_id = principal_id
	_depth = instance.context.get("__subworkflow_depth__", 0)
	if _depth + 1 > 5:
		# W-07: refusal happens in the engine so no host child row is created.
		failure = {"reason": "depth_exceeded"}
		instance.context.setdefault(SUBWORKFLOW_KEY, {})["failure"] = failure
		return [
			OutboxEnvelope(
				kind="wf.subworkflow.fail_local",
				tenant_id=tenant_id,
				body={
					"parent_instance_id": instance.id,
					"parent_state": state_def.name,
					"reason": "depth_exceeded",
				},
				correlation_id=instance.id,
				dedupe_key=f"sub:fail:{instance.id}:{instance.seq}:{state_def.name}",
			)
		]
	instance.context["__subworkflow_depth__"] = _depth + 1
	instance.context[SUBWORKFLOW_KEY] = {
		"key": state_def.subworkflow_key,
		"state": state_def.name,
		"status": "running",
	}
	instance.history.append(f"subworkflow:started:{state_def.subworkflow_key}")
	return [
		OutboxEnvelope(
			kind="wf.subworkflow.start",
			tenant_id=tenant_id,
			body={
				"parent_instance_id": instance.id,
				"parent_def_key": wd.key,
				"subworkflow_key": state_def.subworkflow_key,
				"return_state": state_def.name,
				"parent_state": state_def.name,
				"depth": _depth + 1,
				"input": apply_input(
					instance.context,
					getattr(state_def, "subworkflow_input", {}) or {},
				),
				"principal_id": _principal_id,
				"input_mapping": getattr(state_def, "subworkflow_input", {}) or {},
				"output_mapping": getattr(state_def, "subworkflow_output", {}) or {},
				"close_policy": getattr(state_def, "subworkflow_close", "request_cancel"),
				"timeout_seconds": getattr(state_def, "subworkflow_timeout_seconds", None),
			},
			correlation_id=instance.id,
			dedupe_key=f"sub:start:{instance.id}:{instance.seq}:{state_def.name}",
		)
	]


class FireTimeoutError(RuntimeError):
	"""A fire ran past its workflow ``execution.timeout_seconds``.

	Raised before the first audit or outbox write, so no side effect was
	recorded and the instance is restored to its state before the fire.
	"""


def _enforce_run_timeout(
	wd: WorkflowDef,
	started: float,
	instance: Instance,
	snapshot: dict[str, Any],
) -> None:
	"""Fail the fire if it has run past the workflow timeout.

	The check sits before any external write. Cancelling a fire in the middle of
	dispatch could leave some audit or outbox rows written and others not, so
	the timeout is a deadline on the fire's own work, not a cancellation.
	"""
	limit = wd.execution.timeout_seconds if wd.execution is not None else None
	if limit is None:
		return
	elapsed = time.monotonic() - started
	if elapsed > limit:
		_restore_instance(instance, snapshot)
		raise FireTimeoutError(
			f"fire on {wd.key!r} ran {elapsed:.3f}s, past timeout_seconds={limit}; "
			"no audit or outbox row was written"
		)


def _snapshot_instance(instance: Instance) -> dict[str, Any]:
	"""Capture a deep copy of every Instance field fire() may mutate.

	Used by the C-01 rollback-on-dispatch-failure path.
	"""

	return {
		"state": instance.state,
		"context": copy.deepcopy(instance.context),
		"created_entities": list(instance.created_entities),
		"saga": copy.deepcopy(instance.saga),
		"history": list(instance.history),
		"seq": instance.seq,
		"tokens": [(t.id, t.region, t.state, dict(t.context)) for t in instance.tokens.list()],
	}


def _restore_instance(instance: Instance, snapshot: dict[str, Any]) -> None:
	"""Restore Instance to *snapshot*. Mutates in place."""

	instance.state = snapshot["state"]
	instance.context = snapshot["context"]
	instance.created_entities = snapshot["created_entities"]
	instance.saga = snapshot["saga"]
	instance.history = snapshot["history"]
	instance.seq = snapshot["seq"]
	ts = TokenSet()
	for (tid, region, state, ctx) in snapshot.get("tokens", []):
		ts.add(Token(id=tid, region=region, state=state, context=ctx))
	instance.tokens = ts


async def _record_rollback_audit(
	audit_sink: Any,
	*,
	wd: WorkflowDef,
	instance: Instance,
	tenant_id: str,
	principal: Principal | None,
	transition_id: str,
	from_state: str,
	to_state: str,
	event: str,
	envelope_kind: str,
	jtbd_id: str | None,
	jtbd_version: str | None,
) -> None:
	payload: dict[str, Any] = {
		"transition_id": transition_id,
		"from_state": from_state,
		"to_state": to_state,
		"restored_state": instance.state,
		"event": event,
		"failed_envelope_kind": envelope_kind,
	}
	if jtbd_id is not None:
		payload["jtbd_id"] = jtbd_id
	if jtbd_version is not None:
		payload["jtbd_version"] = jtbd_version
	try:
		await audit_sink.record(
			AuditEvent(
				kind=f"wf.{wd.key}.transition_rolled_back",
				subject_kind=wd.subject_kind,
				subject_id=instance.id,
				tenant_id=tenant_id,
				actor_user_id=principal.user_id if principal else None,
				payload=payload,
			)
		)
	except Exception:
		# Preserve the original outbox failure surface. Transactional hosts
		# use dispatch_ports=False and persist rollback-free rows atomically.
		return


def _is_terminal(wd: WorkflowDef, state_name: str) -> bool:
	for s in wd.states:
		if s.name == state_name:
			return s.kind in ("terminal_success", "terminal_fail")
	return False


def make_context(tenant_id: str, principal: Principal, *, elevated: bool = False) -> ExecutionContext:
	"""Convenience builder mirrored by host adapters."""
	return ExecutionContext(tenant_id=tenant_id, principal=principal, elevated=elevated)
