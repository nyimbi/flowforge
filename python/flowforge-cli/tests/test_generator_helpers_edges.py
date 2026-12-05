"""Gate and permission extraction in generator helpers, plugin coercion, the
compliance text formatter, lock init+verify in one run, and lint domain and
default-bundle handling.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from typer.testing import CliRunner

from flowforge_cli.jtbd.generators.authorization_tests import _event_permissions
from flowforge_cli.jtbd.generators.domain_router import _event_permissions_by_event
from flowforge_cli.jtbd.plugins import coerce_generator_plugin
from flowforge_cli.commands.jtbd_compliance_lint import _format_text
from flowforge_cli.main import app

runner = CliRunner()

_STAGES = [{"name": n} for n in ("discover", "execute", "error_handle", "report", "audit")]


def _bundle_with(jtbds: list[dict[str, Any]]) -> dict[str, Any]:
	return {
		"project": {"name": "gen-edge", "package": "gen_edge", "domain": "claims", "tenancy": "single", "languages": ["en"], "currencies": ["USD"]},
		"shared": {"roles": ["adjuster"], "permissions": []},
		"jtbds": jtbds,
	}


def _jtbd(jtbd_id: str, **extra: Any) -> dict[str, Any]:
	spec: dict[str, Any] = {
		"id": jtbd_id,
		"title": jtbd_id,
		"actor": {"role": "adjuster"},
		"situation": "s",
		"motivation": "m",
		"outcome": "o",
		"success_criteria": ["sc"],
		"stages": _STAGES,
	}
	spec.update(extra)
	return spec


def _write(path: Path, data: Any) -> Path:
	path.write_text(json.dumps(data), encoding="utf-8")
	return path


# The helpers read only ``jtbd.transitions``. normalize() adds its own generated
# transitions, so these tests pass a plain object carrying exactly the input.
def _with_transitions(transitions: list[dict[str, Any]]) -> SimpleNamespace:
	return SimpleNamespace(transitions=transitions)


def test_event_permissions_skip_non_permission_gates() -> None:
	jtbd = _with_transitions(
		[
			{"event": "submit", "gates": [{"kind": "role", "role": "adjuster"}, {"kind": "permission", "permission": "claim.submit"}]},
			{"event": "approve", "gates": [{"kind": "role", "role": "adjuster"}]},
		]
	)
	assert _event_permissions(jtbd) == (("submit", "claim.submit"),)


def test_event_permissions_by_event_ignores_eventless_transitions_and_other_gates() -> None:
	jtbd = _with_transitions(
		[
			{"gates": [{"kind": "permission", "permission": "orphan.write"}]},
			{"event": "submit", "gates": [{"kind": "role", "role": "adjuster"}, {"kind": "permission", "permission": "claim.submit"}]},
			{"event": "submit", "gates": [{"kind": "permission", "permission": "claim.submit"}]},
		]
	)
	assert _event_permissions_by_event(jtbd) == (("submit", ("claim.submit",)),)


# ---------------------------------------------------------------- plugin coercion


def test_function_declaring_scope_is_its_own_emitter() -> None:
	def emit_fn(ctx: Any) -> dict[str, Any]:
		return {}

	emit_fn.scope = "jtbd"  # type: ignore[attr-defined]
	plugin = coerce_generator_plugin(emit_fn)
	assert plugin.emit is emit_fn
	assert (plugin.name, plugin.scope) == ("emit_fn", "jtbd")


# ---------------------------------------------------------------- compliance text formatter


def test_format_text_handles_issues_without_hints_and_failing_status() -> None:
	bundle_issue = SimpleNamespace(severity="warning", rule="b.rule", message="bundle note", fixhint=None)
	result_issue = SimpleNamespace(severity="error", rule="r.rule", message="spec note", fixhint=None)
	report = SimpleNamespace(
		ok=False,
		bundle_issues=[bundle_issue],
		results=[SimpleNamespace(jtbd_id="claim_intake", issues=[result_issue])],
		warnings=lambda: [bundle_issue],
	)
	text = _format_text(report, "bundle-1")
	assert "[WRN] bundle — b.rule: bundle note" in text
	assert "[ERR] claim_intake — r.rule: spec note" in text
	assert "fixhint" not in text
	assert "FAIL" in text


# ---------------------------------------------------------------- lock: init and verify together


def test_lock_init_and_verify_in_one_invocation(tmp_path: Path) -> None:
	bundle = _write(tmp_path / "bundle.json", _bundle_with([_jtbd("claim_intake")]))
	result = runner.invoke(app, ["jtbd", "lock", str(bundle), "--init", "--verify"])
	assert result.exit_code == 0, result.output
	assert "wrote" in result.output
	assert "lockfile verified" in result.output


# ---------------------------------------------------------------- lint: domain filter and default bundle


def test_lint_domain_filter_keeps_only_matching_prefix(tmp_path: Path) -> None:
	bundle = _write(
		tmp_path / "bundle.json",
		_bundle_with([_jtbd("claim_intake", stages=[]), _jtbd("billing_refund", stages=[])]),
	)
	result = runner.invoke(app, ["jtbd", "lint", str(bundle), "--domain", "claim"])
	assert result.exit_code == 1, result.output
	assert "claim_intake" in result.output
	assert "billing_refund" not in result.output


def test_lint_discovers_default_bundle_in_cwd(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	_write(tmp_path / "jtbd-bundle.json", _bundle_with([_jtbd("claim_intake", stages=[])]))
	result = runner.invoke(app, ["jtbd", "lint"])
	assert result.exit_code == 1, result.output
	assert "claim_intake" in result.output


def test_lint_without_any_bundle_reports_the_missing_file(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	result = runner.invoke(app, ["jtbd", "lint"])
	assert result.exit_code == 1
	assert "no bundle file found" in result.output
