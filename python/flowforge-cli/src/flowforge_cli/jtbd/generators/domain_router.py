"""Emit a FastAPI router shim per JTBD (uses flowforge-fastapi)."""

from __future__ import annotations

from .._render import render
from ..normalize import NormalizedBundle, NormalizedJTBD
from .._types import GeneratedFile


def _event_permissions_by_event(jtbd: NormalizedJTBD) -> tuple[tuple[str, tuple[str, ...]], ...]:
	permissions_by_event: dict[str, set[str]] = {}
	for transition in jtbd.transitions:
		event = str(transition.get("event", ""))
		if not event:
			continue
		for gate in transition.get("gates") or ():
			if gate.get("kind") == "permission" and gate.get("permission"):
				permissions_by_event.setdefault(event, set()).add(str(gate["permission"]))
	return tuple(
		(event, tuple(sorted(permissions)))
		for event, permissions in sorted(permissions_by_event.items())
	)


def generate(bundle: NormalizedBundle, jtbd: NormalizedJTBD) -> GeneratedFile:
	content = render(
		"domain_router.py.j2",
		project=bundle.project,
		jtbd=jtbd,
		event_permissions_by_event=_event_permissions_by_event(jtbd),
	)
	return GeneratedFile(
		path=f"backend/src/{bundle.project.package}/routers/{jtbd.module_name}_router.py",
		content=content,
	)
