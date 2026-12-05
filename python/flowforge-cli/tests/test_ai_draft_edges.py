"""``jtbd ai-draft`` with the LLM stubbed.

Only the model boundary is replaced: ``LlmProviderClaude`` and the generator's
``generate`` call. The draft is then linted by the real linter and written or
printed by the real command code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from flowforge_cli.main import app

runner = CliRunner()


@dataclass
class _Result:
	spec: Any
	inferred_compliance: tuple[str, ...] = ()
	inferred_sensitivity: tuple[str, ...] = ()
	retried: bool = False


class _Spec:
	def __init__(self, data: dict[str, Any]) -> None:
		self._data = data

	def model_dump(self, *, mode: str, exclude_none: bool) -> dict[str, Any]:
		return dict(self._data)


_STAGES = [{"name": n} for n in ("discover", "execute", "error_handle", "report", "audit")]

# Lint-clean through the draft linter: all required stages, and no actor role
# (the draft linter has no shared roles, so any declared actor role is a warning).
GOOD_DRAFT: dict[str, Any] = {
	"id": "claim_intake",
	"title": "File a claim",
	"situation": "policyholder needs to file an FNOL",
	"motivation": "recover insured losses",
	"outcome": "claim accepted into triage",
	"success_criteria": ["queued within 24h"],
	"stages": _STAGES,
}


@pytest.fixture()
def llm(monkeypatch):
	"""Install a stub LLM and generator; the test sets ``state.result`` or ``state.error``."""

	state = SimpleNamespace(result=None, error=None, calls=[], api_keys=[])

	class _StubLlm:
		def __init__(self, api_key: str) -> None:
			state.api_keys.append(api_key)

	class _StubGenerator:
		def __init__(self, llm: Any) -> None:
			self.llm = llm

		async def generate(self, description: str, bundle_context: Any = None) -> _Result:
			state.calls.append((description, bundle_context))
			if state.error is not None:
				raise state.error
			return state.result

	import flowforge_jtbd.ai.nl_to_jtbd as nl
	import flowforge_jtbd.ports.llm_claude as claude

	monkeypatch.setattr(claude, "LlmProviderClaude", _StubLlm)
	monkeypatch.setattr(nl, "NlToJtbdGenerator", _StubGenerator)
	monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
	return state


def _result(draft: dict[str, Any], **kwargs: Any) -> _Result:
	return _Result(spec=_Spec(draft), **kwargs)


def test_fails_closed_without_api_key(monkeypatch, llm) -> None:
	monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 1
	assert "ANTHROPIC_API_KEY is not set" in result.output
	assert llm.calls == []


def test_reports_missing_ai_dependencies(monkeypatch, llm) -> None:
	monkeypatch.setitem(__import__("sys").modules, "flowforge_jtbd.ai.nl_to_jtbd", None)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 1
	assert "cannot import AI modules" in result.output


def test_rejects_missing_bundle_context(tmp_path: Path, llm) -> None:
	result = runner.invoke(
		app,
		["jtbd", "ai-draft", "file a claim", "--bundle-context", str(tmp_path / "none.json")],
	)
	assert result.exit_code == 1
	assert "bundle-context not found" in result.output


def test_generation_errors_are_reported(llm) -> None:
	llm.error = RuntimeError("model overloaded")
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 1
	assert "generation failed: model overloaded" in result.output


def test_clean_draft_prints_json_and_hints(llm) -> None:
	llm.result = _result(GOOD_DRAFT, inferred_compliance=("GDPR",), inferred_sensitivity=("PII",), retried=True)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 0, result.output
	assert json.loads(result.stdout)["id"] == "claim_intake"
	assert llm.api_keys == ["test-key"]


def test_hints_and_retry_note_reach_stderr(llm) -> None:
	llm.result = _result(GOOD_DRAFT, inferred_compliance=("GDPR", "CCPA"), inferred_sensitivity=("PII",), retried=True)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"], catch_exceptions=False)
	assert result.exit_code == 0, result.output
	assert "inferred compliance regimes: GDPR, CCPA" in result.output
	assert "inferred data sensitivity: PII" in result.output
	assert "succeeded after one retry" in result.output


def test_clean_draft_is_written_to_out_path(tmp_path: Path, llm) -> None:
	llm.result = _result(GOOD_DRAFT)
	out = tmp_path / "draft.json"
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim", "--out", str(out)])
	assert result.exit_code == 0, result.output
	assert f"Draft written to {out}" in result.output
	assert json.loads(out.read_text(encoding="utf-8"))["id"] == "claim_intake"


def test_linter_errors_block_writing_without_commit(tmp_path: Path, llm) -> None:
	llm.result = _result({"id": "broken"})
	out = tmp_path / "draft.json"
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim", "--out", str(out)])
	assert result.exit_code == 1
	assert "file not written because linter found errors" in result.output
	assert not out.exists()


def test_commit_forces_write_despite_linter_errors(tmp_path: Path, llm) -> None:
	llm.result = _result({"id": "broken"})
	out = tmp_path / "draft.json"
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim", "--out", str(out), "--commit"])
	assert out.exists()
	assert f"Draft written to {out}" in result.output
	assert result.exit_code != 0


def test_linter_warnings_print_the_draft_and_exit_two(llm) -> None:
	llm.result = _result({**GOOD_DRAFT, "actor": {"role": "policyholder"}})
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 2
	assert '"actor"' in result.stdout
	assert "actor_role_undeclared" in result.output


def test_linter_errors_without_out_print_and_fail(llm) -> None:
	llm.result = _result({"id": "broken"})
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 1
	assert '"id": "broken"' in result.output


def test_bundle_context_supplies_shared_roles_and_domain(tmp_path: Path, llm) -> None:
	context = tmp_path / "bundle.json"
	context.write_text(json.dumps({"project": {"name": "p"}, "shared": {"roles": ["adjuster"]}}), encoding="utf-8")
	llm.result = _result(GOOD_DRAFT)
	result = runner.invoke(
		app,
		["jtbd", "ai-draft", "file a claim", "--bundle-context", str(context), "--domain", "insurance"],
	)
	assert result.exit_code == 0, result.output
	_, supplied = llm.calls[0]
	assert supplied["shared"]["roles"] == ["adjuster"]
	assert supplied["project"]["domain"] == "insurance"


def test_domain_alone_builds_a_minimal_context(llm) -> None:
	llm.result = _result(GOOD_DRAFT)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim", "--domain", "health"])
	assert result.exit_code == 0, result.output
	_, supplied = llm.calls[0]
	assert supplied == {"project": {"domain": "health"}, "shared": {"roles": [], "permissions": []}}


def test_linter_crash_is_reported_as_warning_not_failure(monkeypatch, llm) -> None:
	import flowforge_jtbd.lint.linter as linter_mod

	def _boom(self, adapted):
		raise RuntimeError("linter broke")

	monkeypatch.setattr(linter_mod.Linter, "lint", _boom)
	llm.result = _result(GOOD_DRAFT)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 0, result.output
	assert "linter raised an exception: linter broke" in result.output


def test_bundle_context_falls_back_to_json_when_yaml_rejects_it(tmp_path: Path, llm) -> None:
	# Tab indentation is valid JSON but not valid YAML, so the loader takes the JSON fallback.
	context = tmp_path / "ctx.json"
	context.write_text('{\n\t"project": {"name": "from-json"},\n\t"shared": {"roles": []}\n}', encoding="utf-8")
	llm.result = _result(GOOD_DRAFT)
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim", "--bundle-context", str(context)])
	assert result.exit_code == 0, result.output
	_, supplied = llm.calls[0]
	assert supplied["project"]["name"] == "from-json"


def test_draft_with_no_lint_findings_prints_no_findings_block(llm) -> None:
	# Including the optional undo stage removes the only info finding a clean draft gets.
	stages = [*GOOD_DRAFT["stages"], {"name": "undo"}]
	llm.result = _result({**GOOD_DRAFT, "stages": stages})
	result = runner.invoke(app, ["jtbd", "ai-draft", "file a claim"])
	assert result.exit_code == 0, result.output
	assert "linter findings on draft" not in result.output
