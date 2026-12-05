"""Edge paths for the Rich output helpers, ``status``, ``new-workflow``,
generator plugin loading, and ``simulate`` fault parsing.

Status runs against a synthetic workspace in tmp_path. Plugins are loaded
from a real module written to tmp_path and put on sys.path.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from flowforge_cli import _ux
from flowforge_cli.jtbd.plugins import GeneratorPlugin, coerce_generator_plugin, load_generator_plugin
from flowforge_cli.main import app
from tests.conftest import _ok_workflow

runner = CliRunner()


@pytest.fixture(autouse=True)
def _reset_verbosity():
	yield
	_ux.configure_verbosity(verbose=False, quiet=False)


# ---------------------------------------------------------------- _ux


def test_verbose_prints_only_when_enabled_and_not_quiet(capsys) -> None:
	_ux.configure_verbosity(verbose=False, quiet=False)
	_ux.verbose("hidden")
	_ux.configure_verbosity(verbose=True, quiet=False)
	_ux.verbose("shown [x]")
	_ux.configure_verbosity(verbose=True, quiet=True)
	_ux.verbose("suppressed")
	out = capsys.readouterr().out
	assert "shown [x]" in out
	assert "hidden" not in out and "suppressed" not in out


def test_success_is_suppressed_when_quiet(capsys) -> None:
	_ux.configure_verbosity(verbose=False, quiet=True)
	_ux.success("quiet done")
	assert "quiet done" not in capsys.readouterr().out

	_ux.configure_verbosity(verbose=False, quiet=False)
	_ux.success("loud done")
	assert "loud done" in capsys.readouterr().out


def test_error_writes_what_why_and_hint_to_stderr(capsys) -> None:
	_ux.error("Thing broke.", why="Reason here.", next_step="Do this.")
	err = capsys.readouterr().err
	assert "Thing broke." in err
	assert "Reason here." in err
	assert "Do this." in err


def test_warning_with_and_without_next_step(capsys) -> None:
	_ux.configure_verbosity(verbose=False, quiet=False)
	_ux.warning("plain warning")
	_ux.warning("guided warning", next_step="Fix it.")
	out = capsys.readouterr().out
	assert "plain warning" in out
	assert "guided warning" in out and "Fix it." in out


def test_warning_is_suppressed_when_quiet(capsys) -> None:
	_ux.configure_verbosity(verbose=False, quiet=True)
	_ux.warning("silenced")
	assert "silenced" not in capsys.readouterr().out


def _echo_shim() -> Any:
	module = SimpleNamespace(echo=lambda *a, **k: None)
	_ux.install_rich_echo(module)
	return module


def test_rich_echo_passes_plain_text_through(capsys) -> None:
	shim = _echo_shim()
	shim.echo("plain line")
	assert "plain line" in capsys.readouterr().out


def test_rich_echo_respects_nl_false(capsys) -> None:
	shim = _echo_shim()
	shim.echo("no newline", nl=False)
	assert capsys.readouterr().out.endswith("no newline")


def test_rich_echo_routes_error_prefix_to_structured_block(capsys) -> None:
	shim = _echo_shim()
	shim.echo("error: bad input", err=True)
	err = capsys.readouterr().err
	assert "Error" in err and "bad input" in err
	assert "Fix the input" in err


def test_rich_echo_routes_warning_prefix_to_structured_block(capsys) -> None:
	shim = _echo_shim()
	shim.echo("warning: soft issue", err=True)
	err = capsys.readouterr().err
	assert "Warning" in err and "soft issue" in err


def test_rich_echo_err_plain_text_goes_to_stderr(capsys) -> None:
	shim = _echo_shim()
	shim.echo("just stderr", err=True)
	assert "just stderr" in capsys.readouterr().err


def test_rich_echo_writes_to_custom_file_object(tmp_path: Path) -> None:
	shim = _echo_shim()
	target = (tmp_path / "out.txt").open("w", encoding="utf-8")
	try:
		shim.echo("to file", file=target)
	finally:
		target.close()
	assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "to file\n"


def test_rich_echo_targets_stderr_when_file_is_stderr(capsys) -> None:
	shim = _echo_shim()
	shim.echo("via stderr handle", file=sys.stderr)
	assert "via stderr handle" in capsys.readouterr().err


def test_rich_echo_is_silent_when_quiet(capsys) -> None:
	shim = _echo_shim()
	_ux.configure_verbosity(verbose=False, quiet=True)
	shim.echo("hidden")
	assert capsys.readouterr().out == ""


def test_rich_echo_renders_none_message_as_blank(capsys) -> None:
	shim = _echo_shim()
	shim.echo()
	assert capsys.readouterr().out == "\n"


def test_install_rich_echo_is_idempotent() -> None:
	shim = _echo_shim()
	first = shim.echo
	_ux.install_rich_echo(shim)
	assert shim.echo is first


# ---------------------------------------------------------------- status


def _workspace(root: Path) -> Path:
	(root / "tests").mkdir(parents=True)
	(root / "tests" / "test_top.py").write_text("def test_a():\n    pass\n\ndef test_b():\n    pass\n", encoding="utf-8")
	(root / "pyproject.toml").write_text("[project]\nname = 'root'\n", encoding="utf-8")

	pkg = root / "python" / "flowforge-alpha"
	(pkg / "tests").mkdir(parents=True)
	(pkg / "pyproject.toml").write_text("[project]\nname = 'flowforge-alpha'\nversion = '1.2.3'\n", encoding="utf-8")
	(pkg / "tests" / "test_alpha.py").write_text("def test_one():\n    pass\n", encoding="utf-8")
	# A directory whose name matches test_*.py: reading it raises OSError, which status skips.
	(pkg / "tests" / "test_unreadable.py").mkdir()

	cli = root / "python" / "flowforge-cli"
	cli.mkdir(parents=True)
	(cli / "pyproject.toml").write_text("[project]\nname = 'flowforge-cli'\nversion = '0.5.0'\n", encoding="utf-8")

	broken = root / "python" / "flowforge-broken"
	broken.mkdir()
	(broken / "pyproject.toml").write_text("this is [not toml", encoding="utf-8")

	shaped = root / "python" / "flowforge-shaped"
	shaped.mkdir()
	(shaped / "pyproject.toml").write_text("project = 'not a table'\n", encoding="utf-8")
	return root


def test_status_json_reports_packages_and_test_counts(tmp_path: Path) -> None:
	workspace = _workspace(tmp_path / "ws")
	result = runner.invoke(app, ["status", "--root", str(workspace), "--json"])
	assert result.exit_code == 0, result.output
	state = json.loads(result.output)
	assert state["version"] == "0.5.0"
	assert state["package_count"] == 4
	names = {p["name"]: p["version"] for p in state["packages"]}
	assert names["flowforge-alpha"] == "1.2.3"
	# Broken and non-table metadata fall back to the directory name and "unknown".
	assert names["flowforge-broken"] == "unknown"
	assert names["flowforge-shaped"] == "unknown"
	# Two top-level tests plus one package test; the directory-named file is skipped.
	assert state["test_count"] == 3


def test_status_text_report_renders_tables(tmp_path: Path) -> None:
	workspace = _workspace(tmp_path / "ws")
	result = runner.invoke(app, ["status", "--root", str(workspace)])
	assert result.exit_code == 0, result.output
	assert "Flowforge Status" in result.output
	assert "Python Packages" in result.output
	assert "flowforge-alpha" in result.output
	assert "status report complete" in result.output


def test_status_without_tests_directory_counts_zero(tmp_path: Path) -> None:
	root = tmp_path / "bare"
	(root / "python").mkdir(parents=True)
	(root / "pyproject.toml").write_text("[project]\nname = 'root'\n", encoding="utf-8")
	result = runner.invoke(app, ["status", "--root", str(root), "--json"])
	assert result.exit_code == 0, result.output
	state = json.loads(result.output)
	assert state["test_file_count"] == 0
	assert state["version"] == "unknown"


def test_status_fails_outside_a_workspace(tmp_path: Path) -> None:
	result = runner.invoke(app, ["status", "--root", str(tmp_path)])
	assert result.exit_code == 1
	assert "Could not find a Flowforge workspace" in result.output


# ---------------------------------------------------------------- new-workflow


def test_new_workflow_rejects_invalid_name(tmp_path: Path) -> None:
	result = runner.invoke(app, ["new-workflow", "1bad name", "--out", str(tmp_path / "x.json")])
	assert result.exit_code == 1
	assert "Workflow name is invalid" in result.output
	assert not (tmp_path / "x.json").exists()


def test_new_workflow_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
	target = tmp_path / "wf.json"
	target.write_text("{}", encoding="utf-8")
	result = runner.invoke(app, ["new-workflow", "claim-intake", "--out", str(target)])
	assert result.exit_code == 1
	assert "Workflow file already exists" in result.output
	assert target.read_text(encoding="utf-8") == "{}"


def test_new_workflow_overwrites_with_force(tmp_path: Path) -> None:
	target = tmp_path / "wf.json"
	target.write_text("{}", encoding="utf-8")
	result = runner.invoke(app, ["new-workflow", "claim-intake", "--out", str(target), "--force"])
	assert result.exit_code == 0, result.output
	assert json.loads(target.read_text(encoding="utf-8"))["key"] == "claim_intake"


def test_new_workflow_default_path_uses_snake_case_directory(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	result = runner.invoke(app, ["new-workflow", "claim-intake"])
	assert result.exit_code == 0, result.output
	assert (tmp_path / "workflows" / "claim_intake" / "workflow_def.json").exists()


# ---------------------------------------------------------------- plugins


_PLUGIN_MODULE = '''
from types import SimpleNamespace

from flowforge_cli.jtbd.plugins import GeneratorPlugin


def emit(ctx):
    return {}


good = GeneratorPlugin(name="good", scope="bundle", emit=emit)
factory = lambda: GeneratorPlugin(name="made", scope="jtbd", emit=emit)
bad_scope = SimpleNamespace(scope="sometimes", emit=emit)
no_emit = SimpleNamespace(scope="jtbd")
named_only = SimpleNamespace(scope="jtbd", generate=emit)
callable_scoped = SimpleNamespace(scope="bundle", name="cs", emit=emit)
'''


@pytest.fixture()
def plugin_module(tmp_path: Path, monkeypatch):
	(tmp_path / "ff_edge_plugins.py").write_text(_PLUGIN_MODULE, encoding="utf-8")
	monkeypatch.syspath_prepend(str(tmp_path))
	sys.modules.pop("ff_edge_plugins", None)
	yield "ff_edge_plugins"
	sys.modules.pop("ff_edge_plugins", None)


def test_load_plugin_accepts_a_declared_plugin(plugin_module: str) -> None:
	plugin = load_generator_plugin(f"{plugin_module}:good")
	assert isinstance(plugin, GeneratorPlugin)
	assert (plugin.name, plugin.scope) == ("good", "bundle")


def test_load_plugin_calls_a_factory(plugin_module: str) -> None:
	plugin = load_generator_plugin(f"{plugin_module}:factory")
	assert plugin.name == "made"


def test_load_plugin_accepts_generate_as_emitter(plugin_module: str) -> None:
	plugin = load_generator_plugin(f"{plugin_module}:named_only")
	assert plugin.emit is not None and plugin.scope == "jtbd"


def test_load_plugin_uses_callable_object_as_emitter(plugin_module: str) -> None:
	plugin = load_generator_plugin(f"{plugin_module}:callable_scoped")
	assert plugin.name == "cs"


@pytest.mark.parametrize(
	("spec", "message"),
	[
		("no_colon_here", "module:attribute"),
		(":missing_module", "module:attribute"),
		("no_such_module_for_flowforge_edge:thing", "could not import generator plugin module"),
		("json:does_not_exist", "does not exist"),
		("json:dumps", "must declare scope"),
	],
)
def test_load_plugin_rejects_bad_specs(spec: str, message: str) -> None:
	with pytest.raises(ValueError, match=message):
		load_generator_plugin(spec)


def test_load_plugin_rejects_invalid_scope(plugin_module: str) -> None:
	with pytest.raises(ValueError, match="scope='bundle' or scope='jtbd'"):
		load_generator_plugin(f"{plugin_module}:bad_scope")


def test_load_plugin_requires_an_emitter(plugin_module: str) -> None:
	with pytest.raises(ValueError, match="must expose an emit"):
		load_generator_plugin(f"{plugin_module}:no_emit")


def test_generator_plugin_validates_its_fields() -> None:
	def emit(ctx: Any) -> dict[str, Any]:
		return {}

	with pytest.raises(ValueError, match="scope must be"):
		GeneratorPlugin(name="x", scope="everywhere", emit=emit)  # type: ignore[arg-type]
	with pytest.raises(ValueError, match="name must be non-empty"):
		GeneratorPlugin(name="", scope="bundle", emit=emit)


def test_coerce_passes_existing_plugin_through() -> None:
	plugin = GeneratorPlugin(name="p", scope="bundle", emit=lambda ctx: {})
	assert coerce_generator_plugin(plugin) is plugin


def test_coerce_names_plugin_from_default_when_attribute_absent() -> None:
	value = SimpleNamespace(scope="jtbd", emit=lambda ctx: {})
	assert coerce_generator_plugin(value, default_name="fallback").name == "fallback"


# ---------------------------------------------------------------- simulate


def _workflow_file(tmp_path: Path) -> Path:
	path = tmp_path / "wf.json"
	path.write_text(json.dumps(_ok_workflow()), encoding="utf-8")
	return path


def test_simulate_rejects_unknown_fault_mode(tmp_path: Path) -> None:
	result = runner.invoke(
		app,
		["simulate", "--def", str(_workflow_file(tmp_path)), "--events", "submit", "--fault", "meteor_strike"],
	)
	assert result.exit_code != 0
	assert "Unknown fault mode 'meteor_strike'" in result.output


def test_simulate_runs_events_without_faults(tmp_path: Path) -> None:
	result = runner.invoke(app, ["simulate", "--def", str(_workflow_file(tmp_path)), "--events", "submit"])
	assert result.exit_code == 0, result.output
	assert "simulation complete" in result.output
	assert "audit events:" in result.output
	assert "fault injection" not in result.output


def test_simulate_reports_registered_faults(tmp_path: Path) -> None:
	result = runner.invoke(
		app,
		[
			"simulate",
			"--def",
			str(_workflow_file(tmp_path)),
			"--events",
			"submit,approve",
			"--fault",
			"gate_fail:review",
		],
	)
	assert result.exit_code == 0, result.output
	assert "fault injection: 1 fault(s) registered" in result.output
	assert "on state='review'" in result.output
	assert "fault injections fired:" in result.output


def test_simulate_fault_without_state_applies_to_any_state(tmp_path: Path) -> None:
	result = runner.invoke(
		app,
		["simulate", "--def", str(_workflow_file(tmp_path)), "--events", "submit", "--fault", "sla_breach"],
	)
	assert result.exit_code == 0, result.output
	assert "(any state)" in result.output


def test_parse_fault_round_trips_mode_and_target() -> None:
	from flowforge_cli.commands.simulate import _parse_fault

	spec = _parse_fault("gate_fail:review")
	assert spec.target_state == "review"
	assert _parse_fault("webhook_5xx").target_state is None
	assert _parse_fault("webhook_5xx:").target_state is None


def test_flatten_events_splits_commas_and_drops_blanks() -> None:
	from flowforge_cli.commands.simulate import _flatten_events

	assert _flatten_events(["a, b", " ,c", ""]) == ["a", "b", "c"]
