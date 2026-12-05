"""Expression parity manifest: the Python operator set is pinned and covered.

The manifest lists every operator the TypeScript evaluator must also handle.
Startup checks the Python registry against it. These tests check that the
shared fixture exercises every name in it, so a new operator cannot ship
without a parity case.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import flowforge.expr.ops  # noqa: F401 - registers the built-in operators
from flowforge.expr import evaluator
from flowforge.expr.parity import (
	ExpressionParityError,
	shipped_operator_names,
	verify_expression_parity,
)

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "cross_runtime" / "fixtures" / "expr_parity_v2.json"


def _ops_used_by_fixture() -> set[str]:
	used: set[str] = set()

	def walk(node: object) -> None:
		if isinstance(node, dict):
			used.update(node.keys())
			for value in node.values():
				walk(value)
		elif isinstance(node, list):
			for item in node:
				walk(item)

	for case in json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]:
		walk(case["expr"])
	return used


def test_manifest_is_the_registered_operators_plus_var() -> None:
	assert shipped_operator_names() == frozenset(evaluator.ops_registry()) | {"var"}


def test_fixture_exercises_every_name_in_the_manifest() -> None:
	missing = shipped_operator_names() - _ops_used_by_fixture()
	assert not missing, f"no parity case for: {sorted(missing)}"


def test_verify_passes_for_the_shipped_runtime() -> None:
	verify_expression_parity()


def test_verify_reports_a_registry_missing_an_operator(monkeypatch) -> None:
	full = dict(evaluator.ops_registry())
	dropped = next(iter(full))
	reduced = {k: v for k, v in full.items() if k != dropped}
	monkeypatch.setattr(evaluator, "ops_registry", lambda: reduced)
	with pytest.raises(ExpressionParityError, match=dropped):
		verify_expression_parity()
