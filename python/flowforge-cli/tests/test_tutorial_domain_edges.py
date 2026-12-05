"""Tutorial ``--domain`` loading and the simulate-step event fallback.

Domain packages are real importable modules written to tmp_path, put on
sys.path, and removed afterwards.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from flowforge_cli.commands.tutorial import _STARTER_BUNDLE
from flowforge_cli.main import app

runner = CliRunner()
_FIRST_JTBD_ID = _STARTER_BUNDLE["jtbds"][0]["id"]


@pytest.fixture()
def domain_packages(tmp_path: Path, monkeypatch):
	root = tmp_path / "pkgs"
	root.mkdir()

	def _pkg(name: str, body: str) -> None:
		pkg = root / name
		pkg.mkdir()
		(pkg / "__init__.py").write_text(textwrap.dedent(body), encoding="utf-8")

	_pkg(
		"flowforge_jtbd_edgedom",
		"""
		from flowforge_cli.commands.tutorial import _STARTER_BUNDLE


		def load_bundle():
		    return dict(_STARTER_BUNDLE)
		""",
	)
	_pkg("flowforge_jtbd_nobundle", "VALUE = 1\n")
	_pkg(
		"flowforge_jtbd_brokenbundle",
		"""
		def load_bundle():
		    raise RuntimeError("bundle file is corrupt")
		""",
	)
	monkeypatch.syspath_prepend(str(root))
	yield
	for name in ("flowforge_jtbd_edgedom", "flowforge_jtbd_nobundle", "flowforge_jtbd_brokenbundle"):
		sys.modules.pop(name, None)


def test_domain_package_that_is_not_installed_is_reported(tmp_path: Path) -> None:
	result = runner.invoke(app, ["tutorial", "--domain", "nope_not_installed", "--out", str(tmp_path / "t"), "--dry-run"])
	assert result.exit_code == 1
	assert "Domain tutorial package is not installed" in result.output
	assert "uv pip install flowforge-jtbd-nope_not_installed" in result.output


def test_domain_package_without_load_bundle_breaks_the_contract(domain_packages, tmp_path: Path) -> None:
	result = runner.invoke(app, ["tutorial", "--domain", "nobundle", "--out", str(tmp_path / "t"), "--dry-run"])
	assert result.exit_code == 1
	assert "missing load_bundle()" in result.output


def test_domain_bundle_that_raises_is_reported(domain_packages, tmp_path: Path) -> None:
	result = runner.invoke(app, ["tutorial", "--domain", "brokenbundle", "--out", str(tmp_path / "t"), "--dry-run"])
	assert result.exit_code == 1
	assert "failed to load" in result.output
	assert "raised RuntimeError" in result.output


def test_domain_bundle_loads_and_is_named_in_output(domain_packages, tmp_path: Path) -> None:
	result = runner.invoke(app, ["tutorial", "--domain", "edgedom", "--out", str(tmp_path / "t"), "--dry-run"])
	assert result.exit_code == 0, result.output
	assert "domain bundle: flowforge-jtbd-edgedom" in result.output


def test_simulate_step_falls_back_to_defaults_when_definition_is_unreadable(tmp_path: Path, caplog) -> None:
	out = tmp_path / "t"
	definition = out / "generated" / "workflows" / _FIRST_JTBD_ID / "definition.json"
	definition.parent.mkdir(parents=True)
	definition.write_text("{ this is not json", encoding="utf-8")

	with caplog.at_level("WARNING", logger="flowforge_cli.commands.tutorial"):
		runner.invoke(app, ["tutorial", "--step", "4", "--out", str(out), "--no-pause"])

	# The warning is logged, not printed, so it is read from the log capture.
	assert "could not derive event names" in caplog.text
	assert "falling back to defaults" in caplog.text


def test_simulate_step_keeps_default_events_when_definition_has_none(tmp_path: Path, caplog) -> None:
	out = tmp_path / "t"
	definition = out / "generated" / "workflows" / _FIRST_JTBD_ID / "definition.json"
	definition.parent.mkdir(parents=True)
	definition.write_text('{"transitions": []}', encoding="utf-8")

	with caplog.at_level("WARNING", logger="flowforge_cli.commands.tutorial"):
		runner.invoke(app, ["tutorial", "--step", "4", "--out", str(out), "--no-pause"])

	assert "could not derive event names" not in caplog.text


def test_simulate_step_uses_events_from_a_readable_definition(tmp_path: Path, caplog) -> None:
	from tests.conftest import _ok_workflow

	out = tmp_path / "t"
	definition = out / "generated" / "workflows" / _FIRST_JTBD_ID / "definition.json"
	definition.parent.mkdir(parents=True)
	definition.write_text(json.dumps(_ok_workflow()), encoding="utf-8")

	with caplog.at_level("WARNING", logger="flowforge_cli.commands.tutorial"):
		runner.invoke(app, ["tutorial", "--step", "4", "--out", str(out), "--no-pause"])

	assert "could not derive event names" not in caplog.text
