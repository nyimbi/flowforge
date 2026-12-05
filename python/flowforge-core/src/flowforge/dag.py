"""DAG authoring: compile a linear dependency chain into a workflow definition.

The chain form covers sequential automation steps. Each node becomes a state,
each dependency becomes a transition on ``complete_<node>``, and the last node
leads to ``<node>_done``. Branches and joins need the ``parallel_map`` and
``parallel_join`` states, so the builder rejects them and says which DSL state
to use. Anything the DSL can express beyond a chain is written in the DSL.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .dsl import WorkflowDef


class DagError(ValueError):
	"""The graph cannot be compiled to a chain definition."""


@dataclass(frozen=True)
class DagNode:
	name: str
	kind: str = "manual_review"


def compile_chain(
	*,
	key: str,
	version: str,
	subject_kind: str,
	nodes: Sequence[DagNode],
	edges: Sequence[tuple[str, str]] | None = None,
) -> WorkflowDef:
	names = [n.name for n in nodes]
	if len(set(names)) != len(names):
		raise DagError(f"duplicate node names: {sorted({n for n in names if names.count(n) > 1})}")
	if edges is None:
		edges = list(zip(names, names[1:]))
	unknown = sorted({x for edge in edges for x in edge if x not in names})
	if unknown:
		raise DagError(f"edges reference unknown nodes: {unknown}")

	out_degree = Counter(a for a, _ in edges)
	in_degree = Counter(b for _, b in edges)
	for node, count in out_degree.items():
		if count > 1:
			raise DagError(f"fan-out from {node!r} needs a parallel_map state; the chain form has no branches")
	for node, count in in_degree.items():
		if count > 1:
			raise DagError(f"join at {node!r} needs a parallel_join state; the chain form has no joins")

	successor = dict(edges)
	starts = [n for n in names if in_degree[n] == 0]
	if not starts:
		raise DagError("cycle: every node has an incoming dependency")
	if len(starts) > 1:
		raise DagError(f"not a chain: more than one start node {starts}")

	order = [starts[0]]
	while order[-1] in successor:
		nxt = successor[order[-1]]
		if nxt in order:
			raise DagError(f"cycle through {nxt!r}")
		order.append(nxt)
	if len(order) != len(names):
		stranded = sorted(set(names) - set(order))
		raise DagError(f"not a chain: nodes {stranded} are not reachable from {starts[0]!r}")

	kinds = {n.name: n.kind for n in nodes}
	last = order[-1]
	terminal = f"{last}_done"
	states = [{"name": n, "kind": kinds[n]} for n in order]
	states.append({"name": terminal, "kind": "terminal_success"})
	transitions = []
	for i, node in enumerate(order):
		target = order[i + 1] if i + 1 < len(order) else terminal
		transitions.append({
			"id": f"{node}_to_{target}",
			"event": f"complete_{node}",
			"from_state": node,
			"to_state": target,
		})
	return WorkflowDef.model_validate({
		"key": key,
		"version": version,
		"subject_kind": subject_kind,
		"initial_state": order[0],
		"states": states,
		"transitions": transitions,
	})


__all__ = ["DagError", "DagNode", "compile_chain"]
