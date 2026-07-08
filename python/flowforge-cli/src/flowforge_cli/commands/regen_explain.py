"""``flowforge regen-explain`` — explain JTBD generator drift without writing."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import typer

from .._io import load_structured, safe_output_path
from ..jtbd import GeneratedFile, generate
from ..jtbd.i18n_sidecars import load_i18n_sidecars
from ..jtbd.overrides import resolve_sidecar
from ..jtbd.parse import JTBDParseError


RegenStatus = Literal["added", "changed", "unchanged", "stale"]


@dataclass(frozen=True)
class RegenExplanation:
	path: str
	status: RegenStatus
	reason: str
	current_sha256: str | None
	generated_sha256: str | None
	current_bytes: int | None
	generated_bytes: int | None
	first_changed_line: int | None = None


def register(app: typer.Typer) -> None:
	app.command(
		"regen-explain",
		help="Explain what jtbd-generate would add or change without writing files.",
	)(regen_explain_cmd)


def regen_explain_cmd(
	jtbd: Path = typer.Option(..., "--jtbd", exists=True, dir_okay=False, help="JTBD bundle file."),
	out: Path = typer.Option(Path.cwd(), "--out", help="Output root to compare against."),
	overrides_path: Path | None = typer.Option(
		None,
		"--overrides",
		exists=False,
		dir_okay=False,
		help="Copy-override sidecar; defaults to co-located <bundle>.overrides.json.",
	),
	plugins: list[str] | None = typer.Option(
		None,
		"--plugin",
		help="Custom generator plugin import spec in module:attribute form; repeatable.",
	),
	include_stale: bool = typer.Option(
		False,
		"--include-stale",
		help="Also list files under --out that are not emitted by the current generator.",
	),
	output_format: str = typer.Option(
		"text",
		"--format",
		help="Output format: text or json.",
	),
	exit_zero: bool = typer.Option(False, "--exit-zero", help="Exit 0 even when drift is present."),
) -> None:
	"""Compare on-disk output with current deterministic generator output."""

	assert jtbd is not None
	out = out.resolve()
	bundle = load_structured(jtbd)
	project = bundle.get("project", {}) if isinstance(bundle, dict) else {}
	languages = project.get("languages") if isinstance(project, dict) else None
	declared_languages = languages if isinstance(languages, list) else ["en"]
	i18n_catalogs = load_i18n_sidecars(jtbd, declared_languages=declared_languages)
	overrides = resolve_sidecar(jtbd, overrides_path)
	try:
		files = generate(
			bundle,
			overrides=overrides,
			i18n_catalogs=i18n_catalogs,
			plugins=plugins,
		)
		report = explain_regen(out, files, include_stale=include_stale)
	except (JTBDParseError, ValueError) as exc:
		raise typer.BadParameter(str(exc)) from exc

	if output_format == "json":
		typer.echo(render_json(report, root=out))
	elif output_format == "text":
		typer.echo(render_text(report, root=out))
	else:
		raise typer.BadParameter("--format must be 'text' or 'json'")

	if not exit_zero and any(row.status in {"added", "changed", "stale"} for row in report):
		raise typer.Exit(1)


def explain_regen(
	root: Path,
	files: list[GeneratedFile],
	*,
	include_stale: bool = False,
) -> list[RegenExplanation]:
	root = root.resolve()
	rows: list[RegenExplanation] = []
	generated_paths: set[str] = set()
	for file in files:
		generated_paths.add(file.path)
		dst = safe_output_path(root, file.path)
		generated_text = file.content
		generated_hash = _sha256(generated_text)
		if not dst.exists():
			rows.append(
				RegenExplanation(
					path=file.path,
					status="added",
					reason="target file does not exist; current JTBD generator would create it",
					current_sha256=None,
					generated_sha256=generated_hash,
					current_bytes=None,
					generated_bytes=len(generated_text.encode("utf-8")),
				)
			)
			continue
		current_text = dst.read_text(encoding="utf-8")
		current_hash = _sha256(current_text)
		if current_text == generated_text:
			rows.append(
				RegenExplanation(
					path=file.path,
					status="unchanged",
					reason="on-disk content matches current JTBD generator output",
					current_sha256=current_hash,
					generated_sha256=generated_hash,
					current_bytes=len(current_text.encode("utf-8")),
					generated_bytes=len(generated_text.encode("utf-8")),
				)
			)
			continue
		line = _first_changed_line(current_text, generated_text)
		rows.append(
			RegenExplanation(
				path=file.path,
				status="changed",
				reason=(
					"content hash differs; current JTBD bundle/generator output no longer "
					"matches the file under --out"
				),
				current_sha256=current_hash,
				generated_sha256=generated_hash,
				current_bytes=len(current_text.encode("utf-8")),
				generated_bytes=len(generated_text.encode("utf-8")),
				first_changed_line=line,
			)
		)

	if include_stale and root.exists():
		for path in sorted(p for p in root.rglob("*") if p.is_file()):
			rel = path.relative_to(root).as_posix()
			if rel in generated_paths:
				continue
			current_text = path.read_text(encoding="utf-8")
			rows.append(
				RegenExplanation(
					path=rel,
					status="stale",
					reason="file exists under --out but is not emitted by the current JTBD generator",
					current_sha256=_sha256(current_text),
					generated_sha256=None,
					current_bytes=len(current_text.encode("utf-8")),
					generated_bytes=None,
				)
			)

	return sorted(rows, key=lambda row: row.path)


def render_text(report: list[RegenExplanation], *, root: Path) -> str:
	counts = Counter(row.status for row in report)
	lines = [
		(
			f"regen-explain: {counts['added']} added, {counts['changed']} changed, "
			f"{counts['unchanged']} unchanged, {counts['stale']} stale under {root}"
		)
	]
	for row in report:
		line = f"{row.status.upper():9} {row.path} - {row.reason}"
		if row.first_changed_line is not None:
			line += f" (first differing line {row.first_changed_line})"
		lines.append(line)
	return "\n".join(lines)


def render_json(report: list[RegenExplanation], *, root: Path) -> str:
	counts = Counter(row.status for row in report)
	payload = {
		"root": str(root),
		"summary": {
			"added": counts["added"],
			"changed": counts["changed"],
			"unchanged": counts["unchanged"],
			"stale": counts["stale"],
		},
		"files": [asdict(row) for row in report],
	}
	return json.dumps(payload, indent=2, sort_keys=True)


def _sha256(text: str) -> str:
	return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _first_changed_line(current: str, generated: str) -> int:
	current_lines = current.splitlines()
	generated_lines = generated.splitlines()
	for index, (left, right) in enumerate(zip(current_lines, generated_lines), start=1):
		if left != right:
			return index
	return min(len(current_lines), len(generated_lines)) + 1
