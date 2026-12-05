"""DAG authoring: a linear dependency chain compiles to a valid, runnable definition.

Shapes the chain form cannot express (fan-out, join, cycles, disconnected
nodes) are rejected with a message that points at the DSL states to use.
"""

from __future__ import annotations

import pytest

from flowforge.compiler.validator import validate
from flowforge.dag import DagError, DagNode, compile_chain
from flowforge.engine.fire import fire, new_instance


def _nodes(*names: str) -> list[DagNode]:
	return [DagNode(name=n) for n in names]


def test_a_chain_compiles_to_a_definition_that_validates() -> None:
	wd = compile_chain(key="onboard", version="1.0.0", subject_kind="account",
		nodes=_nodes("collect", "verify", "activate"))
	assert validate(wd).ok
	assert wd.initial_state == "collect"


async def test_a_compiled_chain_runs_from_start_to_its_terminal_state() -> None:
	wd = compile_chain(key="onboard", version="1.0.0", subject_kind="account",
		nodes=_nodes("collect", "verify", "activate"))
	inst = new_instance(wd)
	await fire(wd, inst, "complete_collect")
	await fire(wd, inst, "complete_verify")
	result = await fire(wd, inst, "complete_activate")
	assert result.terminal is True
	assert inst.state == "activate_done"


def test_a_cycle_is_rejected() -> None:
	with pytest.raises(DagError, match="cycle"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("a", "b"), edges=[("a", "b"), ("b", "a")])


def test_fan_out_is_rejected_with_a_pointer_to_the_dsl() -> None:
	with pytest.raises(DagError, match="fan-out.*parallel_map"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("a", "b", "c"), edges=[("a", "b"), ("a", "c")])


def test_a_join_is_rejected_with_a_pointer_to_the_dsl() -> None:
	with pytest.raises(DagError, match="join.*parallel_join"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("a", "b", "c"), edges=[("a", "c"), ("b", "c")])


def test_a_disconnected_node_is_rejected() -> None:
	with pytest.raises(DagError, match="not a chain"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("a", "b", "c"), edges=[("a", "b")])


def test_duplicate_node_names_are_rejected() -> None:
	with pytest.raises(DagError, match="duplicate"):
		compile_chain(key="k", version="1", subject_kind="x", nodes=_nodes("a", "a"))


def test_an_edge_to_an_unknown_node_is_rejected() -> None:
	with pytest.raises(DagError, match="unknown nodes"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("a", "b"), edges=[("a", "ghost")])


def test_a_cycle_disconnected_from_the_start_is_rejected_as_not_a_chain() -> None:
	with pytest.raises(DagError, match="not a chain.*reachable"):
		compile_chain(key="k", version="1", subject_kind="x",
			nodes=_nodes("s", "p", "q"), edges=[("p", "q"), ("q", "p")])
