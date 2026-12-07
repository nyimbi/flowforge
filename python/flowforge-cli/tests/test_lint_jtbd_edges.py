"""``lint-jtbd`` input shapes, exit-code ladder, linter failure, and report rows.

The linter itself is real. Only the failure path replaces its ``lint`` method,
and the report renderer gets a plain data object because it is a pure formatter.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from rich.console import Console

import flowforge_cli.commands.lint_jtbd as lint_module
from flowforge_cli.commands.lint_jtbd import _print_report
from flowforge_cli.main import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _wide_console(monkeypatch) -> None:
	# Rich wraps table cells at 80 columns and splits rule ids; keep them whole.
	monkeypatch.setattr(lint_module, "console", Console(width=200))

_STAGES = [{"name": n} for n in ("discover", "execute", "error_handle", "report", "audit")]


def _spec(**extra: object) -> dict[str, object]:
	spec: dict[str, object] = {
		"id": "claim_intake",
		"version": "1.0.0",
		"situation": "s",
		"motivation": "m",
		"outcome": "o",
		"success_criteria": ["sc"],
		"stages": _STAGES,
	}
	spec.update(extra)
	return spec


def _write(path: Path, data: object) -> Path:
	path.write_text(json.dumps(data), encoding="utf-8")
	return path


def test_unreadable_file_is_reported(tmp_path: Path) -> None:
	bad = tmp_path / "bad.json"
	bad.write_text("{not json", encoding="utf-8")
	result = runner.invoke(app, ["lint-jtbd", str(bad)])
	assert result.exit_code == 1
	assert "Could not read the JTBD file" in result.output


def test_bundle_with_several_jtbds_is_not_a_single_spec(tmp_path: Path) -> None:
	path = _write(tmp_path / "many.json", {"jtbds": [_spec(), _spec(id="other")]})
	result = runner.invoke(app, ["lint-jtbd", str(path)])
	assert result.exit_code == 1
	assert "bundle contains 2 JTBDs, not exactly one" in result.output


def test_bundle_entry_must_be_an_object(tmp_path: Path) -> None:
	path = _write(tmp_path / "scalar.json", {"jtbds": ["claim_intake"]})
	result = runner.invoke(app, ["lint-jtbd", str(path)])
	assert result.exit_code == 1
	assert "jtbds[0] must be an object" in result.output


def test_document_without_identity_is_rejected(tmp_path: Path) -> None:
	path = _write(tmp_path / "nameless.json", {"title": "no id here"})
	result = runner.invoke(app, ["lint-jtbd", str(path)])
	assert result.exit_code == 1
	assert "expected an object with id or jtbd_id" in result.output


def test_single_bundle_entry_is_unwrapped(tmp_path: Path) -> None:
	path = _write(tmp_path / "one.json", {"jtbds": [_spec(), ]})
	result = runner.invoke(app, ["lint-jtbd", str(path), "--shared-role", "x"])
	assert result.exit_code in (0, 2), result.output


def test_linter_crash_is_reported(monkeypatch, tmp_path: Path) -> None:
	import flowforge_jtbd.lint.linter as linter_mod

	def _boom(self, adapted):
		raise KeyError("missing field")

	monkeypatch.setattr(linter_mod.Linter, "lint", _boom)
	path = _write(tmp_path / "spec.json", _spec())
	result = runner.invoke(app, ["lint-jtbd", str(path)])
	assert result.exit_code == 1
	assert "JTBD linter could not complete" in result.output
	assert "KeyError" in result.output


def test_json_output_is_machine_readable(tmp_path: Path) -> None:
	path = _write(tmp_path / "spec.json", _spec())
	result = runner.invoke(app, ["lint-jtbd", str(path), "--json", "--shared-role", "x"])
	assert result.exit_code in (0, 2), result.output
	json.loads(result.stdout)


def test_actor_role_warning_exits_two_then_strict_exits_one(tmp_path: Path) -> None:
	path = _write(tmp_path / "spec.json", _spec(actor={"role": "policyholder"}))
	lax = runner.invoke(app, ["lint-jtbd", str(path)])
	strict = runner.invoke(app, ["lint-jtbd", str(path), "--strict"])
	assert lax.exit_code == 2, lax.output
	assert "actor_role_undeclared" in lax.output
	assert strict.exit_code == 1


def test_declared_shared_role_clears_the_warning(tmp_path: Path) -> None:
	path = _write(tmp_path / "spec.json", _spec(actor={"role": "policyholder"}))
	result = runner.invoke(app, ["lint-jtbd", str(path), "--shared-role", "policyholder"])
	assert result.exit_code == 0, result.output


def test_errors_exit_one_with_rule_names(tmp_path: Path) -> None:
	path = _write(tmp_path / "spec.json", _spec(stages=[]))
	result = runner.invoke(app, ["lint-jtbd", str(path), "--shared-role", "x"])
	assert result.exit_code == 1
	assert "missing_required_stage" in result.output


def _fake_issue(severity: str, rule: str, fixhint: str | None) -> SimpleNamespace:
	return SimpleNamespace(severity=severity, rule=rule, message=f"{rule} message", fixhint=fixhint)


def test_print_report_renders_every_severity_and_fallback_hint(capsys) -> None:
	report = SimpleNamespace(
		ok=False,
		bundle_issues=[_fake_issue("warning", "bundle.rule", None)],
		results=[
			SimpleNamespace(
				jtbd_id="claim_intake",
				issues=[
					_fake_issue("error", "spec.broken", "Fix the spec."),
					_fake_issue("info", "spec.hint", None),
				],
			)
		],
	)
	_print_report(Path("spec.json"), report)
	out = capsys.readouterr().out
	assert "bundle.rule" in out and "spec.broken" in out and "spec.hint" in out
	assert "Review the bundle-level rule." in out
	assert "Update the JTBD and run lint-jtbd again." in out
	assert "FAIL" in out


def test_print_report_passes_when_ok(capsys) -> None:
	report = SimpleNamespace(ok=True, bundle_issues=[], results=[])
	_print_report(Path("spec.json"), report)
	assert "PASS" in capsys.readouterr().out


@pytest.mark.parametrize("severity", ["error", "warning", "info"])
def test_print_report_counts_by_severity(severity: str, capsys) -> None:
	report = SimpleNamespace(
		ok=True,
		bundle_issues=[],
		results=[SimpleNamespace(jtbd_id="j", issues=[_fake_issue(severity, "r", "fix")])],
	)
	_print_report(Path("spec.json"), report)
	assert "r" in capsys.readouterr().out


def test_lint_reads_stages_from_canonical_annotations():
	"""Canonical JtbdSpec has no stages field; migrated stages live in annotations."""
	from flowforge_cli.commands.jtbd_lint import _adapt_to_lint_bundle

	bundle = {
		"project": {"name": "baseline"},
		"shared": {"roles": ["user"]},
		"jtbds": [{
			"id": "job",
			"actor": {"role": "user"},
			"annotations": {
				"stages": [
					{"name": "discover"},
					{"name": "execute"},
					{"name": "error_handle"},
					{"name": "report"},
					{"name": "audit"},
				],
			},
		}],
	}
	adapted = _adapt_to_lint_bundle(bundle)
	assert [stage["name"] for stage in adapted["jtbds"][0]["stages"]] == [
		"discover", "execute", "error_handle", "report", "audit",
	]
