"""Remaining command edges: regen-explain formats, simulate truncation,
migration-safety text and markdown rewrites, compliance with no findings,
regen change-line detection, and example epilog attachment.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from types import SimpleNamespace

import typer
from typer.testing import CliRunner

from flowforge_cli.commands.regen_explain import _first_changed_line
from flowforge_cli.main import _apply_example_epilogs, app
from tests.conftest import _ok_workflow

runner = CliRunner()


def _write_json(path: Path, data: object) -> Path:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(data), encoding="utf-8")
	return path


def _jtbd_bundle() -> dict[str, object]:
	return {
		"project": {"name": "remain", "package": "remain", "domain": "claims", "tenancy": "single", "languages": ["en"], "currencies": ["USD"]},
		"shared": {"roles": ["adjuster"], "permissions": []},
		"jtbds": [
			{
				"id": "claim_intake",
				"title": "File a claim",
				"actor": {"role": "adjuster"},
				"situation": "s",
				"motivation": "m",
				"outcome": "o",
				"success_criteria": ["sc"],
			}
		],
	}


# ---------------------------------------------------------------- regen-explain


def test_regen_explain_text_format_renders_report(tmp_path: Path) -> None:
	bundle = _write_json(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(
		app,
		["regen-explain", "--jtbd", str(bundle), "--out", str(tmp_path / "generated"), "--format", "text"],
	)
	assert result.output.strip(), result.output
	assert "Traceback" not in result.output


def test_regen_explain_json_format_is_parseable(tmp_path: Path) -> None:
	bundle = _write_json(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(
		app,
		["regen-explain", "--jtbd", str(bundle), "--out", str(tmp_path / "generated"), "--format", "json"],
	)
	assert result.exit_code in (0, 1), result.output
	json.loads(result.stdout)


def test_regen_explain_rejects_unknown_format(tmp_path: Path) -> None:
	bundle = _write_json(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(
		app,
		["regen-explain", "--jtbd", str(bundle), "--out", str(tmp_path / "generated"), "--format", "yaml"],
	)
	assert result.exit_code != 0
	assert "--format must be 'text' or 'json'" in result.output


def test_regen_explain_reports_unparseable_bundle_as_bad_parameter(tmp_path: Path) -> None:
	bad = tmp_path / "bad.json"
	bad.write_text("{\"jtbds\": [{\"id\": 1}]}", encoding="utf-8")
	result = runner.invoke(
		app,
		["regen-explain", "--jtbd", str(bad), "--out", str(tmp_path / "generated"), "--format", "text"],
	)
	assert result.exit_code != 0
	assert "Traceback" not in result.output


def test_first_changed_line_locates_divergence_and_length_mismatch() -> None:
	assert _first_changed_line("a\nb\nc", "a\nX\nc") == 2
	assert _first_changed_line("a\nb", "a\nb\nc") == 3
	assert _first_changed_line("a\nb\nc", "a\nb") == 3
	assert _first_changed_line("same", "same") == 2


# ---------------------------------------------------------------- simulate truncation


def test_simulate_notes_events_skipped_after_the_run_reaches_terminal(tmp_path: Path) -> None:
	# webhook_5xx lets the run reach the terminal state after two events; the rest are not processed.
	workflow = _write_json(tmp_path / "wf.json", _ok_workflow())
	result = runner.invoke(
		app,
		[
			"simulate",
			"--def",
			str(workflow),
			"--events",
			"submit,approve,approve,approve",
			"--fault",
			"webhook_5xx",
		],
	)
	assert result.exit_code == 0, result.output
	assert "2 event(s) not processed" in result.output


# ---------------------------------------------------------------- migration-safety rendering


def _migration(directory: Path, name: str, body: str) -> None:
	directory.mkdir(parents=True, exist_ok=True)
	(directory / name).write_text(textwrap.dedent(body), encoding="utf-8")


_CREATE_INDEX = """
from alembic import op

revision = "idx"
down_revision = None


def upgrade() -> None:
    op.create_index("ix_users_email", "users", ["email"])


def downgrade() -> None:
    pass
"""

def test_migration_markdown_renders_online_safe_rewrite_block(tmp_path: Path) -> None:
	versions = tmp_path / "versions"
	_migration(versions, "idx.py", _CREATE_INDEX)
	result = runner.invoke(app, ["migration-safety", str(versions), "--format", "markdown"])
	assert "Online-safe rewrite:" in result.output
	assert "```python" in result.output


def test_migration_text_prints_online_rewrite_when_offered(tmp_path: Path) -> None:
	versions = tmp_path / "versions"
	_migration(versions, "idx.py", _CREATE_INDEX)
	result = runner.invoke(app, ["migration-safety", str(versions)])
	assert "blast radius:" in result.output
	assert "online-safe rewrite:" in result.output


def test_text_printer_omits_rewrite_block_when_finding_has_none(capsys) -> None:
	from flowforge_cli.commands.migration_safety import _print_text

	finding = SimpleNamespace(
		severity=SimpleNamespace(value="error"),
		location="versions/drop.py:7",
		rule="drop_column",
		message="drops a column in use",
		blast_radius="reads fail",
		suggested_rewrite="deprecate first",
		online_safe_rewrite=None,
	)
	_print_text(SimpleNamespace(migrations=[], findings=[finding]))  # type: ignore[arg-type]
	out = capsys.readouterr().out
	assert "blast radius: reads fail" in out
	assert "online-safe rewrite" not in out


# ---------------------------------------------------------------- compliance: no findings


def test_compliance_lint_reports_clean_bundle_as_ok(tmp_path: Path) -> None:
	bundle = _write_json(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle)])
	assert result.exit_code == 0, result.output
	assert "ok — no compliance issues found" in result.output
	assert "result: ok" in result.output


# ---------------------------------------------------------------- example epilogs


def test_example_epilogs_attach_to_named_and_unnamed_commands() -> None:
	sub = typer.Typer()

	@sub.command("lint")
	def _lint() -> None:
		pass

	@sub.command("custom-tool")
	def _custom() -> None:
		pass

	@sub.command("preset", epilog="already set")
	def _preset() -> None:
		pass

	root = typer.Typer()

	@root.command()
	def status_cmd() -> None:
		pass

	root.add_typer(sub, name="jtbd")
	_apply_example_epilogs(root)
	_apply_example_epilogs(sub, prefix="jtbd")

	by_name = {c.name: c for c in sub.registered_commands}
	assert by_name["lint"].epilog and "jtbd lint" in by_name["lint"].epilog
	assert by_name["custom-tool"].epilog is None
	assert by_name["preset"].epilog == "already set"

	root_cmd = root.registered_commands[0]
	assert root_cmd.epilog and "flowforge status" in root_cmd.epilog


def test_example_epilogs_skip_unnamed_entries_and_unnamed_groups() -> None:
	unnamed_command = SimpleNamespace(name=None, callback=None, epilog=None)
	unnamed_group = SimpleNamespace(name=None, typer_instance=SimpleNamespace(info=SimpleNamespace(name=None)))
	named_group_without_instance = SimpleNamespace(name="ghost", typer_instance=None)
	group = SimpleNamespace(
		registered_commands=[unnamed_command],
		registered_groups=[unnamed_group, named_group_without_instance],
	)
	_apply_example_epilogs(group)  # type: ignore[arg-type]
	assert unnamed_command.epilog is None


def test_example_epilogs_take_group_name_from_its_typer_info() -> None:
	inner = typer.Typer(name="jtbd")

	@inner.command("lint")
	def _lint() -> None:
		pass

	group = SimpleNamespace(
		registered_commands=[],
		registered_groups=[SimpleNamespace(name=None, typer_instance=inner)],
	)
	_apply_example_epilogs(group)  # type: ignore[arg-type]
	lint = inner.registered_commands[0]
	assert lint.epilog and "jtbd lint" in lint.epilog
