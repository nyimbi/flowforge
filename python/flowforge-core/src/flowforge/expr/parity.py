"""Startup check that the Python expression runtime matches the shared contract.

``operators.json`` lists every operator the TypeScript evaluator must also
implement. The fixture test checks that each name has a parity case. This
module checks at startup that the running registry matches the list, so a
host cannot boot with a runtime that disagrees with the contract.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources

from . import evaluator


class ExpressionParityError(RuntimeError):
	"""The registered operators differ from the shipped contract."""


@cache
def shipped_operator_names() -> frozenset[str]:
	text = resources.files("flowforge.expr").joinpath("operators.json").read_text(encoding="utf-8")
	return frozenset(json.loads(text)["operators"])


def verify_expression_parity() -> None:
	expected = shipped_operator_names()
	actual = frozenset(evaluator.ops_registry()) | {"var"}
	missing = sorted(expected - actual)
	extra = sorted(actual - expected)
	if missing or extra:
		raise ExpressionParityError(f"expression operators drift: missing={missing} extra={extra}")


__all__ = ["ExpressionParityError", "shipped_operator_names", "verify_expression_parity"]
