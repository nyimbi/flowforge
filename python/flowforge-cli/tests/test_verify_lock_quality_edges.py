"""Command-level coverage for ``verify``, ``jtbd lock``, ``jtbd bundle-fork``,
``jtbd quality-score`` and ``jtbd compliance-lint``.

All commands run through the real Typer app with CliRunner. Bundles and
workflow definitions are written to pytest's tmp_path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from flowforge_cli.main import app
from tests.conftest import _ok_workflow

runner = CliRunner()


def _jtbd_bundle(**extra_jtbd: Any) -> dict[str, Any]:
	jtbd: dict[str, Any] = {
		"id": "claim_intake",
		"title": "File a claim",
		"actor": {"role": "policyholder", "external": True},
		"situation": "policyholder needs to file an FNOL",
		"motivation": "recover insured losses",
		"outcome": "claim accepted into triage",
		"success_criteria": ["queued within 24h"],
		"data_capture": [
			{"id": "claimant_name", "kind": "text", "label": "Claimant", "required": True, "pii": True},
		],
	}
	jtbd.update(extra_jtbd)
	return {
		"project": {
			"name": "edge-demo",
			"package": "edge_demo",
			"domain": "claims",
			"tenancy": "single",
			"languages": ["en"],
			"currencies": ["USD"],
		},
		"shared": {"roles": ["adjuster"], "permissions": []},
		"jtbds": [jtbd],
	}


def _write(path: Path, data: Any) -> Path:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(data), encoding="utf-8")
	return path


# ---------------------------------------------------------------- verify


def test_verify_reports_ok_for_a_valid_definition(tmp_path: Path) -> None:
	path = _write(tmp_path / "claim.json", _ok_workflow())
	result = runner.invoke(app, ["verify", "--def", str(path)])
	assert result.exit_code == 0, result.output
	assert "verify ok: 1 definition(s)" in result.output


def test_verify_fails_when_no_definitions_are_found(tmp_path: Path) -> None:
	result = runner.invoke(app, ["verify", "--root", str(tmp_path / "missing")])
	assert result.exit_code == 1
	assert "no workflow definitions found" in result.output


def test_verify_flags_unknown_state_gate_and_effect_kinds(tmp_path: Path) -> None:
	wf = _ok_workflow()
	wf["states"][0]["kind"] = "teleport"
	wf["transitions"][0]["gates"][0]["kind"] = "vibes"
	wf["transitions"][0]["effects"][0]["kind"] = "summon"
	path = _write(tmp_path / "bad.json", wf)

	result = runner.invoke(app, ["verify", "--def", str(path)])

	assert result.exit_code == 1
	assert "state 'intake' has unknown kind 'teleport'" in result.output
	assert "gate[0] unknown kind 'vibes'" in result.output
	assert "effect[0] unknown kind 'summon'" in result.output
	assert "verify failed:" in result.output


def test_verify_surfaces_non_mapping_documents_as_errors(tmp_path: Path) -> None:
	path = _write(tmp_path / "list_doc.json", ["not", "a", "mapping"])
	result = runner.invoke(app, ["verify", "--def", str(path)])
	assert result.exit_code != 0
	assert "expected a mapping at the top level" in str(result.exception)


def test_verify_scans_a_directory_root(tmp_path: Path) -> None:
	_write(tmp_path / "workflows" / "claim" / "definition.json", _ok_workflow())
	result = runner.invoke(app, ["verify", "--root", str(tmp_path / "workflows")])
	assert result.exit_code == 0, result.output
	assert "claim_intake@1.0.0: ok" in result.output


def test_verify_no_strict_tolerates_warnings(tmp_path: Path, monkeypatch) -> None:
	import flowforge_cli.commands.verify as verify_mod
	from flowforge.compiler.validator import ValidationReport

	def _warned(_raw: Any) -> ValidationReport:
		report = ValidationReport()
		report.warnings.append("heads up")
		return report

	monkeypatch.setattr(verify_mod, "_validate", _warned)
	path = _write(tmp_path / "w.json", _ok_workflow())

	strict = runner.invoke(app, ["verify", "--def", str(path)])
	relaxed = runner.invoke(app, ["verify", "--def", str(path), "--no-strict"])

	assert strict.exit_code == 1
	assert "WARN  heads up" in strict.output
	assert relaxed.exit_code == 0, relaxed.output


# ---------------------------------------------------------------- jtbd lock


def test_lock_init_writes_lockfile_and_verify_accepts_it(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())

	init = runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"])
	assert init.exit_code == 0, init.output
	assert "pins           : 1" in init.output

	verify = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert verify.exit_code == 0, verify.output
	assert "lockfile verified (1 pins" in verify.output


def test_lock_requires_init_or_verify(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "lock", str(bundle)])
	assert result.exit_code == 1
	assert "pass --init" in result.output


def test_lock_rejects_missing_bundle(tmp_path: Path) -> None:
	result = runner.invoke(app, ["jtbd", "lock", str(tmp_path / "nope.json"), "--init"])
	assert result.exit_code == 1
	assert "bundle not found" in result.output


def test_lock_verify_without_lockfile_points_at_init(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	assert "lockfile not found" in result.output


def test_lock_verify_rejects_unparseable_lockfile(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	(tmp_path / "bundle.lock.json").write_text("{\"not\": \"a lockfile\"}", encoding="utf-8")
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	assert "lockfile parse failed" in result.output


def test_lock_verify_detects_tampered_body_hash(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	assert runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"]).exit_code == 0

	lock_path = tmp_path / "bundle.lock.json"
	data = json.loads(lock_path.read_text(encoding="utf-8"))
	original = data["body_hash"]
	# Flip one hex digit so the stored hash is well-formed but no longer matches the body.
	data["body_hash"] = ("1" if original[0] != "1" else "2") + original[1:]
	lock_path.write_text(json.dumps(data), encoding="utf-8")

	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	# The model rejects a body that no longer hashes to its stored body_hash, before the command's own check.
	assert "lockfile parse failed" in result.output
	assert "body_hash" in result.output


def test_lock_verify_detects_null_body_hash(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	assert runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"]).exit_code == 0

	lock_path = tmp_path / "bundle.lock.json"
	data = json.loads(lock_path.read_text(encoding="utf-8"))
	data["body_hash"] = None
	lock_path.write_text(json.dumps(data), encoding="utf-8")

	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	assert "body_hash mismatch" in result.output


def test_lock_verify_reports_pin_drift_in_both_directions(tmp_path: Path) -> None:
	bundle_data = _jtbd_bundle()
	bundle = _write(tmp_path / "bundle.json", bundle_data)
	assert runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"]).exit_code == 0

	# Lock pins claim_intake. Change the bundle to a new id: the old pin is removed
	# and the new one is missing from the lock.
	bundle_data["jtbds"][0]["id"] = "claim_renamed"
	_write(bundle, bundle_data)
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	assert "new in bundle, missing from lock: claim_renamed" in result.output
	assert "in lock but removed from bundle: claim_intake" in result.output


def test_lock_verify_reports_changed_spec_hash(tmp_path: Path) -> None:
	bundle_data = _jtbd_bundle()
	bundle = _write(tmp_path / "bundle.json", bundle_data)
	assert runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"]).exit_code == 0

	bundle_data["jtbds"][0]["outcome"] = "claim rejected"
	_write(bundle, bundle_data)
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--verify"])
	assert result.exit_code == 1
	assert "hash mismatch for claim_intake" in result.output


def test_lock_init_to_custom_output_path(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	out = tmp_path / "custom" / "pins.lock.json"
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--init", "--out", str(out)])
	assert result.exit_code == 0, result.output
	assert out.exists()


def test_lock_derives_defaults_for_jtbds_without_id_or_version(tmp_path: Path) -> None:
	data = _jtbd_bundle()
	data["jtbds"] = [{"jtbd_id": "legacy_id"}, {}]
	bundle = _write(tmp_path / "bundle.json", data)
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--init"])
	assert result.exit_code == 0, result.output
	assert "pins           : 2" in result.output
	pins = json.loads((tmp_path / "bundle.lock.json").read_text(encoding="utf-8"))["pins"]
	assert {p["jtbd_id"] for p in pins} == {"legacy_id", "unknown"}


# ---------------------------------------------------------------- jtbd bundle-fork


def test_bundle_fork_rejects_missing_source(tmp_path: Path) -> None:
	result = runner.invoke(app, ["jtbd", "bundle-fork", str(tmp_path / "nope.json"), "copy"])
	assert result.exit_code == 1
	assert "source bundle not found" in result.output


def test_bundle_fork_writes_target_bundle(tmp_path: Path) -> None:
	source = _write(tmp_path / "src.json", _jtbd_bundle())
	out = tmp_path / "forked"
	result = runner.invoke(app, ["jtbd", "bundle-fork", str(source), "copy", "--out", str(out)])
	assert result.exit_code == 0, result.output
	assert "target_name     : copy" in result.output
	assert "+ claim_intake" in result.output
	assert any(out.rglob("*.json"))


# ---------------------------------------------------------------- jtbd quality-score


def test_quality_score_text_report_passes_with_zero_threshold(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "quality-score", str(bundle), "--threshold", "0"])
	assert result.exit_code == 0, result.output
	assert "claim_intake:" in result.output
	assert "result: ok" in result.output


def test_quality_score_fails_when_every_spec_is_below_threshold(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "quality-score", str(bundle), "--threshold", "100"])
	assert result.exit_code == 1
	assert "[LOW]" in result.output
	assert "result: FAIL" in result.output


def test_quality_score_json_output(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "quality-score", str(bundle), "--json", "--threshold", "0"])
	assert result.exit_code == 0, result.output
	payload = json.loads(result.output)
	assert payload["all_pass"] is True
	assert payload["jtbds"][0]["id"] == "claim_intake"
	assert payload["jtbds"][0]["dimensions"]


def test_quality_score_json_reports_failure(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "quality-score", str(bundle), "--json", "--threshold", "100"])
	assert result.exit_code == 1
	assert json.loads(result.output)["all_pass"] is False


def test_quality_score_rejects_missing_bundle(tmp_path: Path) -> None:
	result = runner.invoke(app, ["jtbd", "quality-score", str(tmp_path / "nope.json")])
	assert result.exit_code == 1
	assert "bundle not found" in result.output


def test_quality_score_warns_on_empty_bundle(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "empty.json", {"project": {"name": "x"}, "jtbds": []})
	result = runner.invoke(app, ["jtbd", "quality-score", str(bundle)])
	assert result.exit_code == 0
	assert "no JTBDs found" in result.output


# ---------------------------------------------------------------- jtbd compliance-lint


def _sensitive_bundle(**jtbd_extra: Any) -> dict[str, Any]:
	return _jtbd_bundle(data_sensitivity=["PII"], **jtbd_extra)


def test_compliance_lint_flags_missing_regimes_for_sensitive_data(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _sensitive_bundle())
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle)])
	assert result.exit_code == 1
	assert "sensitivity_implies_regime" in result.output or "missing required compliance" in result.output


def test_compliance_lint_json_format_reports_rule_issues(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _sensitive_bundle())
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--format", "json"])
	assert result.exit_code == 1, result.output
	payload = json.loads(result.output)
	assert payload["bundle_id"] == "edge-demo"
	assert payload["ok"] is False
	issues = [i for r in payload["results"] for i in r["issues"]]
	assert any("GDPR" in i["message"] for i in issues)


def test_compliance_lint_passes_when_regimes_are_declared(tmp_path: Path) -> None:
	bundle = _write(
		tmp_path / "bundle.json",
		_sensitive_bundle(compliance=["GDPR", "CCPA"]),
	)
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle)])
	assert result.exit_code == 0, result.output
	assert "result: ok" in result.output
	assert "sensitivity_implies_regime" not in result.output


def test_compliance_lint_regime_filter_drops_other_regimes(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _sensitive_bundle())
	everything = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--format", "json"])
	only_hipaa = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--regime", "HIPAA", "--format", "json"])
	assert everything.exit_code == 1 and only_hipaa.exit_code == 0, only_hipaa.output
	assert json.loads(only_hipaa.output)["ok"] is True


def test_compliance_lint_strict_fails_on_warnings_only(tmp_path: Path, monkeypatch) -> None:
	import flowforge_cli.commands.jtbd_compliance_lint as cl

	class _WarnOnly:
		ok = True

		def warnings(self) -> list[str]:
			return ["soft"]

	monkeypatch.setattr(cl, "_filter_regime", lambda report, regime: report)
	monkeypatch.setattr(cl, "_format_text", lambda report, bundle_id: "rendered")

	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	import flowforge_jtbd.lint.linter as linter_mod

	monkeypatch.setattr(linter_mod.Linter, "lint", lambda self, adapted: _WarnOnly())

	lax = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--no-strict"])
	strict = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--strict"])
	assert lax.exit_code == 0, lax.output
	assert strict.exit_code == 1, strict.output


def test_compliance_lint_reports_linter_crash_as_error(tmp_path: Path, monkeypatch) -> None:
	import flowforge_jtbd.lint.linter as linter_mod

	def _boom(self, adapted):
		raise RuntimeError("rule pack exploded")

	monkeypatch.setattr(linter_mod.Linter, "lint", _boom)
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle)])
	assert result.exit_code == 1
	assert "compliance linter raised an exception: rule pack exploded" in result.output


def test_compliance_lint_rejects_unknown_regime(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _jtbd_bundle())
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(bundle), "--regime", "not-a-regime"])
	assert result.exit_code == 1
	assert "unknown regime" in result.output


def test_compliance_lint_rejects_missing_bundle(tmp_path: Path) -> None:
	result = runner.invoke(app, ["jtbd", "compliance-lint", str(tmp_path / "nope.json")])
	assert result.exit_code == 1
	assert "bundle not found" in result.output
