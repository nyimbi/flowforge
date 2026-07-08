"""Emit server-side authorization tests per JTBD permission."""

from __future__ import annotations

from .._render import render
from .._types import GeneratedFile
from ..normalize import NormalizedBundle, NormalizedJTBD


def _event_permissions(jtbd: NormalizedJTBD) -> tuple[tuple[str, str], ...]:
	pairs: set[tuple[str, str]] = set()
	for transition in jtbd.transitions:
		for gate in transition.get("gates") or ():
			if gate.get("kind") == "permission" and gate.get("permission"):
				pairs.add((str(transition.get("event", "")), str(gate["permission"])))
	return tuple(sorted(pairs))


def generate(bundle: NormalizedBundle, jtbd: NormalizedJTBD) -> GeneratedFile:
	role = bundle.shared_roles[0] if bundle.shared_roles else "generated_authorized"
	content = render(
		"tests/test_authorization.py.j2",
		project=bundle.project,
		jtbd=jtbd,
		role=role,
		event_permissions=_event_permissions(jtbd),
	)
	return GeneratedFile(
		path=f"backend/tests/{jtbd.module_name}/test_authorization.py",
		content=content,
	)


__all__ = ["generate"]
