from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from flowforge_cli._io import load_structured, safe_output_path
from flowforge_cli.commands.regen_explain import (
	explain_regen,
	render_json,
	render_text,
)
from flowforge_cli.jtbd import GeneratedFile, generate
from flowforge_cli.main import app


runner = CliRunner()


def test_explain_regen_reports_added_changed_unchanged_and_stale(tmp_path: Path) -> None:
	root = tmp_path / "generated"
	root.mkdir()
	(root / "same.txt").write_text("same\n", encoding="utf-8")
	(root / "changed.txt").write_text("old\n", encoding="utf-8")
	(root / "stale.txt").write_text("stale\n", encoding="utf-8")

	report = explain_regen(
		root,
		[
			GeneratedFile(path="added.txt", content="new\n"),
			GeneratedFile(path="changed.txt", content="new\n"),
			GeneratedFile(path="same.txt", content="same\n"),
		],
		include_stale=True,
	)

	statuses = {row.path: row.status for row in report}
	assert statuses == {
		"added.txt": "added",
		"changed.txt": "changed",
		"same.txt": "unchanged",
		"stale.txt": "stale",
	}
	changed = next(row for row in report if row.path == "changed.txt")
	assert changed.first_changed_line == 1
	assert changed.current_sha256 != changed.generated_sha256

	as_json = json.loads(render_json(report, root=root))
	assert as_json["summary"] == {
		"added": 1,
		"changed": 1,
		"unchanged": 1,
		"stale": 1,
	}
	as_text = render_text(report, root=root)
	assert "ADDED" in as_text
	assert "CHANGED" in as_text
	assert "UNCHANGED" in as_text
	assert "STALE" in as_text


def test_regen_explain_json_exits_nonzero_for_empty_target(
	jtbd_bundle: Path,
	tmp_path: Path,
) -> None:
	out = tmp_path / "generated"

	r = runner.invoke(
		app,
		[
			"regen-explain",
			"--jtbd",
			str(jtbd_bundle),
			"--out",
			str(out),
			"--format",
			"json",
		],
	)

	assert r.exit_code == 1
	payload = json.loads(r.output)
	assert payload["summary"]["added"] > 0
	assert payload["summary"]["changed"] == 0
	assert payload["summary"]["unchanged"] == 0


def test_regen_explain_detects_single_drift_after_generation(
	jtbd_bundle: Path,
	tmp_path: Path,
) -> None:
	out = tmp_path / "generated"
	bundle = load_structured(jtbd_bundle)
	files = generate(bundle)
	for file in files:
		dst = safe_output_path(out, file.path)
		dst.parent.mkdir(parents=True, exist_ok=True)
		dst.write_text(file.content, encoding="utf-8")
	(out / "README.md").write_text("local edit\n", encoding="utf-8")

	r = runner.invoke(
		app,
		[
			"regen-explain",
			"--jtbd",
			str(jtbd_bundle),
			"--out",
			str(out),
			"--format",
			"json",
			"--exit-zero",
		],
	)

	assert r.exit_code == 0, r.output
	payload = json.loads(r.output)
	assert payload["summary"]["changed"] == 1
	(changed,) = [row for row in payload["files"] if row["status"] == "changed"]
	assert changed["path"] == "README.md"
	assert changed["first_changed_line"] == 1
