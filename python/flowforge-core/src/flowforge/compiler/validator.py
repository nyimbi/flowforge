"""Workflow definition validator.

Per portability §10.3 example output, the validator checks:

* JSON schema (via :mod:`jsonschema`)
* unreachable states
* dead-end transitions (referencing missing states)
* duplicate priorities for the same (from_state, event)
* lookup-permission gating (every lookup mentions a permission gate)
* sub-workflow cycles
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from ..dsl import WorkflowDef
from ..expr import check_arity


class ValidationError(Exception):
	"""Raised by ``validate(strict=True)`` on the first issue."""


@dataclass
class ValidationReport:
	errors: list[str] = field(default_factory=list)
	warnings: list[str] = field(default_factory=list)

	@property
	def ok(self) -> bool:
		return not self.errors


_WD_SCHEMA: dict[str, Any] | None = None


def _wd_schema() -> dict[str, Any]:
	global _WD_SCHEMA
	if _WD_SCHEMA is None:
		try:
			res = files("flowforge.dsl.schema").joinpath("workflow_def.schema.json")
			_WD_SCHEMA = json.loads(res.read_text())
		except (ModuleNotFoundError, FileNotFoundError):
			# Fallback for editable installs where importlib.resources misses package data.
			here = Path(__file__).resolve().parent.parent / "dsl" / "schema" / "workflow_def.schema.json"
			_WD_SCHEMA = json.loads(here.read_text())
	assert _WD_SCHEMA is not None
	return _WD_SCHEMA


def _check_schema(data: dict[str, Any], report: ValidationReport) -> None:
	validator = Draft202012Validator(_wd_schema())
	for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
		path = "/".join(str(p) for p in err.absolute_path) or "<root>"
		report.errors.append(f"schema at {path}: {err.message}")


def _check_wait_and_map_states(wd: WorkflowDef, report: ValidationReport) -> None:
	"""Structural rules for parallel_map, timer, signal_wait, and subworkflow.

	Each rule makes a stall impossible by construction: a wait state always
	has an event that releases it, and a map state always has a join.
	"""
	for st in wd.states:
		outgoing = [t for t in wd.transitions if t.from_state == st.name]

		if st.kind == "timer":
			if st.timer_seconds is None:
				report.errors.append(f"timer state {st.name!r} requires timer_seconds")
			if not outgoing:
				report.errors.append(f"timer state {st.name!r} has no outgoing transitions")
			for t in outgoing:
				if t.event != "timer_elapsed":
					report.errors.append(
						f"transition {t.id!r} leaves timer state {st.name!r} on event {t.event!r}; "
						"timer transitions must use event 'timer_elapsed'"
					)

		elif st.kind == "signal_wait":
			if not st.signal_name:
				report.errors.append(f"signal_wait state {st.name!r} requires signal_name")
			if not outgoing:
				report.errors.append(f"signal_wait state {st.name!r} has no outgoing transitions")
			for t in outgoing:
				if t.event != st.signal_name:
					report.errors.append(
						f"transition {t.id!r} leaves signal_wait state {st.name!r} on event {t.event!r}; "
						f"it must match signal_name {st.signal_name!r}"
					)

		elif st.kind == "subworkflow":
			if not st.subworkflow_key:
				report.errors.append(f"subworkflow state {st.name!r} requires subworkflow_key")
			if not outgoing:
				report.errors.append(f"subworkflow state {st.name!r} has no outgoing transitions")
			for t in outgoing:
				if t.event != "subworkflow_complete":
					report.errors.append(
						f"transition {t.id!r} leaves subworkflow state {st.name!r} on event {t.event!r}; "
						"subworkflow transitions must use event 'subworkflow_complete'"
					)

		elif st.kind == "parallel_map":
			if not st.fork_items_expr:
				report.errors.append(f"parallel_map state {st.name!r} requires fork_items_expr")
			if len(outgoing) != 1:
				report.errors.append(
					f"parallel_map state {st.name!r} must have exactly one outgoing (branch) transition, "
					f"found {len(outgoing)}"
				)
				continue
			branch = outgoing[0]
			if branch.guards or branch.gates or branch.effects:
				report.errors.append(
					f"parallel_map branch transition {branch.id!r} must not declare guards, gates or effects; "
					"put per-item logic on the branch target's transitions"
				)
			targets = {t.to_state for t in wd.transitions if t.from_state == branch.to_state}
			join_kinds = {s.kind for s in wd.states if s.name in targets}
			if len(targets) != 1 or join_kinds != {"parallel_join"}:
				report.errors.append(
					f"parallel_map branch target {branch.to_state!r} must lead to a single parallel_join state"
				)
			else:
				(join,) = targets
				if not any(t.from_state == join for t in wd.transitions):
					report.errors.append(f"parallel_join state {join!r} must have an outgoing transition")


def _check_state_topology(wd: WorkflowDef, report: ValidationReport) -> None:
	state_names = {s.name for s in wd.states}
	if wd.initial_state not in state_names:
		report.errors.append(f"initial_state {wd.initial_state!r} not declared in states")

	# dead-end: transitions referencing missing states
	for t in wd.transitions:
		if t.from_state not in state_names:
			report.errors.append(f"transition {t.id}: from_state {t.from_state!r} not declared")
		if t.to_state not in state_names:
			report.errors.append(f"transition {t.id}: to_state {t.to_state!r} not declared")

	# unreachable: BFS from initial_state
	reachable = {wd.initial_state}
	graph: dict[str, list[str]] = defaultdict(list)
	for t in wd.transitions:
		graph[t.from_state].append(t.to_state)
	frontier = [wd.initial_state]
	while frontier:
		cur = frontier.pop()
		for nxt in graph.get(cur, ()):
			if nxt not in reachable:
				reachable.add(nxt)
				frontier.append(nxt)
	for s in wd.states:
		if s.name not in reachable and s.kind not in ("terminal_success", "terminal_fail"):
			report.errors.append(f"unreachable state {s.name!r}")
		# Allow terminals only if reachable
		if s.kind in ("terminal_success", "terminal_fail") and s.name not in reachable:
			report.errors.append(f"unreachable terminal {s.name!r}")


def _check_priorities(wd: WorkflowDef, report: ValidationReport) -> None:
	bucket: dict[tuple[str, str], dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
	for t in wd.transitions:
		bucket[(t.from_state, t.event)][t.priority].append(t.id)
	for (state, event), prio_map in bucket.items():
		for prio, ids in prio_map.items():
			if len(ids) > 1:
				report.errors.append(
					f"duplicate priority {prio} for ({state!r}, {event!r}): {ids}"
				)


def _check_subworkflow_cycle(wd: WorkflowDef, report: ValidationReport) -> None:
	# A simple check: no state with kind=subworkflow may name itself.
	for s in wd.states:
		if s.kind == "subworkflow" and s.subworkflow_key == wd.key:
			report.errors.append(f"subworkflow cycle: {s.name!r} -> {wd.key!r}")


def _check_hibernate_fields(wd: WorkflowDef, report: ValidationReport) -> None:
	"""Hibernate fields are only meaningful on hibernate states and effects."""
	for st in wd.states:
		if st.hibernate_seconds is not None:
			if st.kind != "hibernate":
				report.errors.append(
					f"state {st.name!r}: hibernate_seconds only allowed on hibernate states"
				)
			elif st.hibernate_seconds < 0:
				report.errors.append(
					f"state {st.name!r}: hibernate_seconds must be non-negative"
				)
	for t in wd.transitions:
		for i, e in enumerate(t.effects):
			if e.hibernate_seconds is not None:
				if e.kind != "hibernate":
					report.errors.append(
						f"transition {t.id!r} effect[{i}]: hibernate_seconds only allowed on hibernate effects"
					)
				elif e.hibernate_seconds < 0:
					report.errors.append(
						f"transition {t.id!r} effect[{i}]: hibernate_seconds must be non-negative"
					)


def _check_effects(wd: WorkflowDef, report: ValidationReport) -> None:
	"""Validate effects grouped by kind."""
	_check_hibernate_fields(wd, report)


def _check_expr_arity(wd: WorkflowDef, report: ValidationReport) -> None:
	"""Compile-time operator check for guard / effect expressions.

	Walks every ``Guard.expr`` and ``Effect.expr`` and surfaces operator
	calls with the wrong arity or unknown operator keys. Pairing this with
	the frozen registry (C-06) gives us replay determinism and prevents
	wrong-arity or typoed operators from reaching the engine at runtime.
	"""

	for t in wd.transitions:
		for i, g in enumerate(t.guards):
			path = f"transition {t.id!r}.guards[{i}].expr"
			report.errors.extend(check_arity(g.expr, path=path, strict_ops=True))
		for i, e in enumerate(t.effects):
			if e.expr is not None:
				path = f"transition {t.id!r}.effects[{i}].expr"
				report.errors.extend(check_arity(e.expr, path=path, strict_ops=True))
			if e.kind == "create_entity" and e.values:
				for key, value in e.values.items():
					path = f"transition {t.id!r}.effects[{i}].values[{key!r}]"
					report.errors.extend(check_arity(value, path=path, strict_ops=True))


def _expr_invokes_lookup(expr: Any) -> bool:
	"""Walk an expression AST and return True iff any node *invokes* a
	``lookup`` operator (or a ``var`` reference under ``lookup.*``).

	E-39 / C-10: this replaces the previous ``"lookup" in json.dumps(...)``
	substring heuristic, which would falsely flag an unrelated string
	literal like ``"lookup_failed"`` and emit a misleading
	permission-gate warning.

	The walker only looks at *operator names* (the single-key dict head)
	and ``var: lookup.*`` paths — string-literal payloads and value
	positions are ignored.
	"""

	if isinstance(expr, dict):
		# Operator dict: single-key {op: args}. The op name is the key.
		if len(expr) == 1:
			(op, arg), = expr.items()
			if op == "lookup":
				return True
			if op == "var" and isinstance(arg, str) and arg.startswith("lookup."):
				return True
			# Recurse into the args (values, lists, nested dicts).
			return _expr_invokes_lookup(arg)
		# Multi-key dict (rare; usually a parsed object literal). Walk values.
		return any(_expr_invokes_lookup(v) for v in expr.values())
	if isinstance(expr, list):
		return any(_expr_invokes_lookup(v) for v in expr)
	# Bare string / number / bool / None — never an op invocation.
	return False


# Gates the engine evaluates (fail-closed at runtime).
_ENGINE_SUPPORTED_GATES = {
	"permission",
	"expr",
	"documents_complete",
	"approval",
	"checklist_complete",
	"co_signature",
	"compliance",
	"custom_webhook",
}
_COMPLIANCE_REGIMES = {
	"GDPR", "SOX", "HIPAA", "PCI-DSS", "ISO27001", "SOC2",
	"NIST-800-53", "CCPA",
}


def _check_gates_enforceable(wd: WorkflowDef, report: ValidationReport) -> None:
	"""P0-1: reject gate kinds the engine cannot enforce.

	A gate that parses but is never evaluated is a silent authorization
	bypass. Keep this in lockstep with engine/gates.py.
	"""
	for t in wd.transitions:
		for i, g in enumerate(t.gates):
			if g.kind not in _ENGINE_SUPPORTED_GATES:
				report.errors.append(
					f"transition {t.id!r} gate[{i}] kind {g.kind!r} is not enforced by the engine; "
					f"supported kinds: {sorted(_ENGINE_SUPPORTED_GATES)}"
				)
			if g.kind == "permission" and not g.permission:
				report.errors.append(
					f"transition {t.id!r} gate[{i}] permission gate requires 'permission'"
				)
			if g.kind == "expr" and g.expr is None:
				report.errors.append(
					f"transition {t.id!r} gate[{i}] expr gate requires 'expr'"
				)
			if g.kind == "co_signature" and not g.signers:
				report.errors.append(
					f"transition {t.id!r} gate[{i}] co_signature requires signers"
				)
			if g.kind == "compliance" and g.regime not in _COMPLIANCE_REGIMES:
				report.errors.append(
					f"transition {t.id!r} gate[{i}] unknown compliance regime: {g.regime}"
				)
			if g.kind == "custom_webhook":
				if not g.url or not (
					g.url.startswith("https://") or g.url.startswith("webhook://")
				):
					report.errors.append(
						f"transition {t.id!r} gate[{i}] webhook url must be https or webhook://"
					)
				if not 1 <= g.timeout_seconds <= 30:
					report.errors.append(
						f"transition {t.id!r} gate[{i}] webhook timeout must be 1..30"
					)
			if g.policy and g.kind != "approval":
				report.errors.append(
					f"transition {t.id!r} gate[{i}] policy only valid on approval gates"
				)
			if g.task_kind and g.kind != "documents_complete":
				report.errors.append(
					f"transition {t.id!r} gate[{i}] task_kind only valid on documents_complete gates"
				)


# Effect kinds whose outbox envelope carries the execution policy, so a
# ``retry`` on them takes effect at runtime. Other kinds ignore it.
_RETRY_CARRYING_EFFECTS = frozenset({"notify", "fork_items", "emit_signal", "http_call"})


def _check_effect_retry(wd: WorkflowDef, report: ValidationReport) -> None:
	for t in wd.transitions:
		for e in t.effects:
			if e.retry is not None and e.kind not in _RETRY_CARRYING_EFFECTS:
				report.warnings.append(
					f"transition {t.id!r}: retry on effect kind {e.kind!r} has no runtime "
					f"effect; retry applies to {', '.join(sorted(_RETRY_CARRYING_EFFECTS))}"
				)


def _check_lookup_permission(wd: WorkflowDef, report: ValidationReport) -> None:
	"""A transition that calls a ``lookup`` op (or ``http_call`` to a
	``/lookup`` URL) must be paired with a permission gate.

	E-39 / C-10: the guard expression walker is AST-aware (see
	:func:`_expr_invokes_lookup`) so a literal string ``"lookup_failed"``
	does not trigger a false positive.
	"""

	for t in wd.transitions:
		uses_lookup = any(_expr_invokes_lookup(g.expr) for g in t.guards)
		if not uses_lookup:
			for e in t.effects:
				if e.kind == "http_call" and (e.url or "").startswith("/lookup"):
					uses_lookup = True
					break
				if e.expr is not None and _expr_invokes_lookup(e.expr):
					uses_lookup = True
					break
		has_perm_gate = any(g.kind == "permission" for g in t.gates)
		if uses_lookup and not has_perm_gate:
			report.warnings.append(
				f"transition {t.id!r} touches a lookup but has no permission gate"
			)


def validate(data: dict[str, Any] | WorkflowDef, *, strict: bool = False) -> ValidationReport:
	"""Validate *data* (raw dict or already-parsed WorkflowDef) and return a report."""

	report = ValidationReport()

	# Schema check on raw dict (preserves all original violations)
	if isinstance(data, WorkflowDef):
		raw = data.model_dump(mode="json")
		wd = data
	else:
		raw = data
		_check_schema(raw, report)
		if report.errors:
			# Avoid raising on parse errors — caller wants the report.
			if strict:
				raise ValidationError(report.errors[0])
			return report
		try:
			wd = WorkflowDef.model_validate(raw)
		except Exception as exc:
			report.errors.append(f"pydantic: {exc}")
			if strict:
				raise ValidationError(report.errors[-1]) from exc
			return report

	_check_wait_and_map_states(wd, report)
	_check_state_topology(wd, report)
	_check_priorities(wd, report)
	_check_subworkflow_cycle(wd, report)
	_check_expr_arity(wd, report)
	_check_effects(wd, report)
	_check_gates_enforceable(wd, report)
	_check_lookup_permission(wd, report)
	_check_effect_retry(wd, report)

	if strict and report.errors:
		raise ValidationError(report.errors[0])
	return report
