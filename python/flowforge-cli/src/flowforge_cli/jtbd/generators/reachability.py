"""Per-JTBD generator: guard-aware reachability checker.

v0.3.0 W4a / item 4 of :doc:`docs/improvements`. Beyond the topology
check the compiler does today, evaluate guards symbolically against the
free variables they reference (``context.<name>``) and decide:

* **Reachable**: there exists an assignment to the guard variables under
  which the transition fires.
* **Unreachable**: the guard contradicts the workflow's preconditions
  (e.g. two transitions sharing ``from_state`` + ``event`` but with
  contradictory guards on the same variable).
* **Unwritable variable**: a guard reads ``context.<X>`` but ``X`` is
  not declared in any JTBD ``data_capture`` field — the production
  context cannot populate it via the synthesised form, so the
  transition is dead in practice even when the symbolic solver finds
  it reachable.

The output lands at ``workflows/<id>/reachability.json`` per JTBD when
``z3-solver`` is installed, and ``workflows/<id>/reachability_skipped.txt``
when it's not. ADR-004 pins the placeholder text so the byte-identical
regen contract holds across both flag values.

Determinism guarantees:

* Transitions sorted by ``(priority, id)`` before checking.
* Guard variables sorted before being declared as z3 booleans.
* JSON output sorted keys, fixed indent.
* z3 invocation per-transition is independent — no global solver state
  leaks between transitions.

Why opt-in extra: per ADR-004, ``z3-solver`` is large (~50 MB) and
shipping it as a hard dep forces every host to pay for it even when
they never run reachability. The placeholder file keeps regen
byte-stable so hosts opting out don't break ``scripts/check_all.sh``
step 8.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from ..normalize import NormalizedBundle, NormalizedJTBD
from .._types import GeneratedFile


# Bidirectional fixture-registry primer (executor residual risk #2 in
# v0.3.0-engineering-plan.md §11). Mirrors the entry in
# ``_fixture_registry._REGISTRY``.
CONSUMES: tuple[str, ...] = (
	"jtbds[].fields",
	"jtbds[].fields[].id",
	"jtbds[].id",
	"jtbds[].initial_state",
	"jtbds[].states",
	"jtbds[].title",
	"jtbds[].transitions",
)


# Placeholder text emitted when ``z3-solver`` is not installed. Frozen
# per ADR-004 — any drift here is a CI failure (the byte-identical
# regen contract treats this file as part of the canonical output).
SKIPPED_PLACEHOLDER: str = (
	"Reachability analysis skipped: z3-solver not installed.\n"
	"Install with: pip install 'flowforge-cli[reachability]'\n"
)


SortKind = Literal["bool", "number", "string"]


def _collect_guard_vars(node: Any, out: set[str]) -> None:
	if isinstance(node, list):
		for item in node:
			_collect_guard_vars(item, out)
		return
	if not isinstance(node, dict):
		return
	if len(node) == 1 and "var" in node:
		v = node.get("var")
		if isinstance(v, str) and v.startswith("context."):
			out.add(v[len("context."):])
		return
	for value in node.values():
		_collect_guard_vars(value, out)


def _guard_vars(transition: dict[str, Any]) -> list[str]:
	"""Return the ``context.<name>`` variables read by *transition*'s guards.

	Returns sorted unique names so the z3 declaration order is deterministic.
	"""

	out: set[str] = set()
	for g in transition.get("guards") or ():
		if g.get("kind") == "expr":
			_collect_guard_vars(g.get("expr") or {}, out)
	return sorted(out)


def _literal_sort(value: Any) -> SortKind:
	if isinstance(value, bool):
		return "bool"
	if isinstance(value, int | float):
		return "number"
	if isinstance(value, str):
		return "string"
	return "bool"


def _context_var_name(node: Any) -> str | None:
	if isinstance(node, dict) and len(node) == 1 and "var" in node:
		value = node.get("var")
		if isinstance(value, str) and value.startswith("context."):
			return value[len("context."):]
	return None


def _op_args(raw: Any) -> list[Any]:
	return raw if isinstance(raw, list) else [raw]


def _expr_to_z3(
	node: Any,
	z3: Any,
	vars_by_name: dict[str, Any],
	sort_by_name: dict[str, SortKind],
	*,
	expected: SortKind = "bool",
) -> Any:
	"""Translate a safe expression subset to z3, falling back to bool vars."""

	def var(name: str, sort: SortKind) -> Any:
		if name in vars_by_name:
			return vars_by_name[name]
		sort_by_name[name] = sort
		if sort == "number":
			vars_by_name[name] = z3.Real(name)
		elif sort == "string":
			vars_by_name[name] = z3.String(name)
		else:
			vars_by_name[name] = z3.Bool(name)
		return vars_by_name[name]

	def literal(value: Any) -> Any:
		if isinstance(value, bool):
			return z3.BoolVal(value)
		if isinstance(value, int | float):
			return z3.RealVal(str(value))
		if isinstance(value, str):
			return z3.StringVal(value)
		return z3.BoolVal(bool(value))

	def operand(value: Any, sort: SortKind) -> Any:
		name = _context_var_name(value)
		if name is not None:
			return var(name, sort)
		return _expr_to_z3(
			value,
			z3,
			vars_by_name,
			sort_by_name,
			expected=sort,
		)

	if not isinstance(node, dict) or len(node) != 1:
		return literal(node)

	((op, raw),) = node.items()
	if op == "var":
		name = _context_var_name(node)
		return var(name, expected) if name is not None else z3.BoolVal(False)

	args = _op_args(raw)
	if op == "and":
		return z3.And(
			*[
				_expr_to_z3(arg, z3, vars_by_name, sort_by_name, expected="bool")
				for arg in args
			]
		)
	if op == "or":
		return z3.Or(
			*[
				_expr_to_z3(arg, z3, vars_by_name, sort_by_name, expected="bool")
				for arg in args
			]
		)
	if op == "not" and len(args) == 1:
		return z3.Not(_expr_to_z3(args[0], z3, vars_by_name, sort_by_name, expected="bool"))
	if op == "between" and len(args) == 3:
		value = operand(args[0], "number")
		lo = operand(args[1], "number")
		hi = operand(args[2], "number")
		return z3.And(value >= lo, value <= hi)
	if op in {">", ">=", "<", "<="} and len(args) == 2:
		left = operand(args[0], "number")
		right = operand(args[1], "number")
		if op == ">":
			return left > right
		if op == ">=":
			return left >= right
		if op == "<":
			return left < right
		return left <= right
	if op in {"==", "!="} and len(args) == 2:
		left_name = _context_var_name(args[0])
		right_name = _context_var_name(args[1])
		if left_name is not None and right_name is None:
			sort = _literal_sort(args[1])
		elif right_name is not None and left_name is None:
			sort = _literal_sort(args[0])
		else:
			sort = "bool"
		left = operand(args[0], sort)
		right = operand(args[1], sort)
		return left == right if op == "==" else left != right

	fallback_vars: dict[str, Any] = {}
	fallback_names: set[str] = set()
	_collect_guard_vars(node, fallback_names)
	for name in sorted(fallback_names):
		fallback_vars[name] = var(name, "bool")
	if fallback_vars:
		return z3.And(*fallback_vars.values())
	return z3.BoolVal(bool(node))


def _check_transition_reachable(transition: dict[str, Any]) -> tuple[bool, str | None]:
	"""Use z3 to decide whether the transition's guard set is satisfiable.

	Returns ``(reachable, witness)``:

	* ``(True, None)`` — no guards (always-fire).
	* ``(True, "<var>=true,...")`` — guards satisfiable; witness is a
	  deterministic stringification of the model.
	* ``(False, None)`` — guards unsatisfiable (contradictory).

	The witness is only used in the JSON output; we keep it
	deterministic (sorted by var name) so two regens produce identical
	bytes even if z3 returns model literals in non-deterministic order.
	"""

	import z3  # local import — caller has already validated importability

	guard_vars = _guard_vars(transition)
	if not guard_vars:
		# No guards → trivially reachable. No solver invocation needed
		# (saves the import cost on hot paths and keeps the output
		# stable when z3 internals change).
		return True, None

	z3_vars: dict[str, Any] = {}
	sort_by_name: dict[str, SortKind] = {}
	solver = z3.Solver()
	for guard in transition.get("guards") or ():
		if guard.get("kind") != "expr":
			continue
		solver.add(
			_expr_to_z3(
				guard.get("expr") or {},
				z3,
				z3_vars,
				sort_by_name,
				expected="bool",
			)
		)

	if solver.check() != z3.sat:
		return False, None

	# z3.Model.eval is symbolic evaluation against the SAT model — it
	# is not Python's built-in eval and runs no string code. We only
	# stringify the resulting z3 literal (true/false) for the witness.
	model = solver.model()
	parts: list[str] = []
	for name in guard_vars:
		val = model.eval(z3_vars[name], model_completion=True)
		parts.append(f"{name}={str(val).lower()}")
	return True, ",".join(parts)


def _detect_unwritable(
	transition: dict[str, Any],
	field_ids: frozenset[str],
) -> list[str]:
	"""Return guard variables not produced by any ``data_capture`` field.

	A guard reading ``context.<X>`` is dead when no field produces ``X``
	— the synthesised form has no input that can populate it, so the
	transition is unreachable in production even when z3 finds the
	guard satisfiable in isolation. Sorted for byte-stability.
	"""

	return sorted(name for name in _guard_vars(transition) if name not in field_ids)


def _build_report(jtbd: NormalizedJTBD) -> dict[str, Any]:
	"""Build the reachability report for *jtbd*. Pure function."""

	field_ids = frozenset(f.id for f in jtbd.fields)
	transitions = sorted(
		[dict(t) for t in jtbd.transitions],
		key=lambda t: (int(t.get("priority", 0)), str(t.get("id", ""))),
	)

	results: list[dict[str, Any]] = []
	reachable_count = 0
	unreachable_count = 0
	unwritable_count = 0

	for t in transitions:
		reachable, witness = _check_transition_reachable(t)
		unwritable = _detect_unwritable(t, field_ids)
		entry: dict[str, Any] = {
			"id": str(t.get("id", "")),
			"event": str(t.get("event", "")),
			"from_state": str(t.get("from_state", "")),
			"to_state": str(t.get("to_state", "")),
			"priority": int(t.get("priority", 0)),
			"guard_vars": _guard_vars(t),
			"reachable": reachable,
		}
		if witness is not None:
			entry["witness"] = witness
		if unwritable:
			entry["unwritable_vars"] = unwritable
			unwritable_count += 1
		if reachable:
			reachable_count += 1
		else:
			unreachable_count += 1
		results.append(entry)

	report: dict[str, Any] = {
		"jtbd_id": jtbd.id,
		"jtbd_title": jtbd.title,
		"initial_state": jtbd.initial_state,
		"summary": {
			"total": len(results),
			"reachable": reachable_count,
			"unreachable": unreachable_count,
			"with_unwritable_vars": unwritable_count,
		},
		"transitions": results,
	}
	return report


def generate(_bundle: NormalizedBundle, jtbd: NormalizedJTBD) -> GeneratedFile:
	"""Emit ``workflows/<id>/reachability.json`` (or the skipped placeholder).

	When ``z3-solver`` is installed the generator runs the symbolic
	check and emits the JSON report. When not installed it emits the
	frozen placeholder per ADR-004 so the byte-identical regen
	contract holds across both flag values (extra installed vs not).
	"""

	try:
		import z3  # noqa: F401 — probe only; the analysis re-imports lazily
	except ImportError:
		return GeneratedFile(
			path=f"workflows/{jtbd.id}/reachability_skipped.txt",
			content=SKIPPED_PLACEHOLDER,
		)

	report = _build_report(jtbd)
	content = json.dumps(report, indent=2, sort_keys=True) + "\n"
	return GeneratedFile(
		path=f"workflows/{jtbd.id}/reachability.json",
		content=content,
	)
