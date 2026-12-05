"""Guard translation in the reachability checker, solved by real z3.

Each case is a transition with one or more guards. The checker answers whether
some context satisfies all of them, and returns a witness when it does.
"""

from __future__ import annotations

from typing import Any

import pytest

from flowforge_cli.jtbd.generators.reachability import _check_transition_reachable


def _guard(expr: Any) -> dict[str, Any]:
	return {"kind": "expr", "expr": expr}


def _transition(*guards: dict[str, Any]) -> dict[str, Any]:
	return {"guards": list(guards)}


@pytest.mark.parametrize(
	("transition", "var"),
	[
		(_transition(_guard({"between": [{"var": "context.amount"}, 1, 10]})), "amount"),
		(_transition(_guard({"==": [{"var": "context.status"}, "open"]})), "status"),
		(_transition(_guard({"!=": [{"var": "context.status"}, "open"]})), "status"),
		(_transition(_guard({"==": [{"var": "context.flag"}, True]})), "flag"),
		(_transition(_guard({">=": [{"var": "context.r"}, 2.5]})), "r"),
		(_transition(_guard({"<": [{"var": "context.r"}, 2.5]})), "r"),
	],
)
def test_satisfiable_guards_are_reachable_with_a_witness(transition: dict[str, Any], var: str) -> None:
	reachable, witness = _check_transition_reachable(transition)
	assert reachable is True
	assert witness is not None and var in witness


def test_contradictory_guards_are_unreachable() -> None:
	transition = _transition(
		_guard({">": [{"var": "context.x"}, 5]}),
		_guard({"<": [{"var": "context.x"}, 3]}),
	)
	assert _check_transition_reachable(transition) == (False, None)


def test_variable_compared_with_variable_is_reachable() -> None:
	reachable, _ = _check_transition_reachable(_transition(_guard({"==": [{"var": "context.a"}, {"var": "context.b"}]})))
	assert reachable is True


def test_boolean_combinators_are_reachable() -> None:
	reachable, witness = _check_transition_reachable(
		_transition(_guard({"or": [{"not": [{"var": "context.p"}]}, {"var": "context.q"}]}))
	)
	assert reachable is True
	assert witness is not None


def test_unknown_operator_falls_back_to_conjunction_of_its_variables() -> None:
	reachable, _ = _check_transition_reachable(_transition(_guard({"xor": [{"var": "context.a"}, {"var": "context.b"}]})))
	assert reachable is True


def test_non_expression_guards_and_empty_transitions_are_ignored() -> None:
	assert _check_transition_reachable(_transition({"kind": "role", "role": "adjuster"})) == (True, None)
	assert _check_transition_reachable({}) == (True, None)


def test_null_literal_compares_as_boolean_false() -> None:
	reachable, witness = _check_transition_reachable(_transition(_guard({"==": [{"var": "context.x"}, None]})))
	assert reachable is True
	assert witness is not None and "x=" in witness


def test_literal_on_the_left_is_matched_against_the_variable_sort() -> None:
	reachable, witness = _check_transition_reachable(_transition(_guard({"==": ["open", {"var": "context.status"}]})))
	assert reachable is True
	assert witness == 'status="open"'


def test_unknown_operator_without_variables_is_its_literal_truth_value() -> None:
	assert _check_transition_reachable(_transition(_guard({"xor": [1, 2]})))[0] is True


def test_expression_guards_are_solved_alongside_non_expression_guards() -> None:
	transition = _transition(
		{"kind": "role", "role": "adjuster"},
		_guard({">": [{"var": "context.x"}, 5]}),
		_guard({"<": [{"var": "context.x"}, 3]}),
	)
	assert _check_transition_reachable(transition) == (False, None)


def test_expression_translator_returns_literal_truth_for_variable_free_unknown_operator() -> None:
	import z3

	from flowforge_cli.jtbd.generators.reachability import _expr_to_z3

	assert z3.is_true(_expr_to_z3({"xor": [1, 2]}, z3, {}, {}))


def test_integer_literal_comparison_is_solved_over_numbers() -> None:
	reachable, witness = _check_transition_reachable(_transition(_guard({"==": [{"var": "context.n"}, 3]})))
	assert reachable is True
	assert witness == "n=3"


def test_variable_outside_the_context_namespace_is_not_a_context_variable() -> None:
	reachable, _ = _check_transition_reachable(_transition(_guard({"==": [{"var": "input.x"}, "v"]})))
	assert reachable is True


def test_context_variable_helper_rejects_names_outside_the_context_namespace() -> None:
	from flowforge_cli.jtbd.generators.reachability import _context_var_name

	assert _context_var_name({"var": "input.x"}) is None
	assert _context_var_name({"var": 5}) is None
	assert _context_var_name({"var": "context.amount"}) == "amount"
