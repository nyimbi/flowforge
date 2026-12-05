"""``flowforge verify`` — startup/CI definition verification.

Checks workflow defs for schema/topology validity and unsupported feature drift.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer

from flowforge.compiler.validator import validate as _validate
from flowforge.dsl.workflow_def import EffectKind, GateKind, StateKind

from .._io import discover_workflow_defs, load_structured


def register(app: typer.Typer) -> None:
	app.command("verify", help="Verify workflow defs are valid and engine-compatible (drift/fail-fast).")(verify_cmd)


def verify_cmd(
	def_path: Path | None = typer.Option(None, "--def", help="Single workflow definition file."),
	root: Path = typer.Option(Path("workflows"), "--root", help="Root directory scanned when --def is omitted."),
	strict: bool = typer.Option(True, "--strict/--no-strict", help="Fail on warnings too."),
) -> None:
	paths = [def_path] if def_path is not None else discover_workflow_defs(root)
	if not paths:
		typer.echo(f"no workflow definitions found under {root}")
		raise typer.Exit(code=1)

	errors = 0
	warnings = 0
	for path in paths:
		raw: Any = load_structured(path)
		report = _validate(raw)
		label = f"{raw.get('key', path.stem)}@{raw.get('version','?')}" if isinstance(raw, dict) else str(path)
		# extra drift checks (explicit)
		if isinstance(raw, dict):
			for s in raw.get("states", []) or []:
				kind = s.get("kind")
				if kind not in set(StateKind.__args__):  # type: ignore[attr-defined]
					report.errors.append(f"state {s.get('name')!r} has unknown kind {kind!r}")
			for t in raw.get("transitions", []) or []:
				for i, g in enumerate(t.get("gates") or []):
					kind = g.get("kind")
					if kind not in set(GateKind.__args__):  # type: ignore[attr-defined]
						report.errors.append(f"transition {t.get('id')!r} gate[{i}] unknown kind {kind!r}")
				for i, e in enumerate(t.get("effects") or []):
					kind = e.get("kind")
					if kind not in set(EffectKind.__args__):  # type: ignore[attr-defined]
						report.errors.append(f"transition {t.get('id')!r} effect[{i}] unknown kind {kind!r}")
		status = "ok" if report.ok and (not strict or not report.warnings) else "failed"
		typer.echo(f"{label}: {status}")
		for e in report.errors:
			typer.echo(f"  ERROR {e}")
		for w in report.warnings:
			typer.echo(f"  WARN  {w}")
		errors += len(report.errors)
		warnings += len(report.warnings)

	if errors or (strict and warnings):
		typer.echo(f"verify failed: {errors} error(s), {warnings} warning(s)")
		raise typer.Exit(code=1)
	typer.echo(f"verify ok: {len(paths)} definition(s), {errors} error(s), {warnings} warning(s)")
