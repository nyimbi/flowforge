"""U40: bundle build and verify CLI."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from flowforge_cli.main import app

DEFINITION = {
    "key": "claim", "version": "1.0.0", "subject_kind": "claim", "initial_state": "draft",
    "states": [
        {"name": "draft", "kind": "automatic"},
        {"name": "done", "kind": "terminal_success"},
    ],
    "transitions": [
        {"id": "t1", "from_state": "draft", "to_state": "done", "event": "go"},
    ],
}


def test_bundle_round_trip(tmp_path):
    runner = CliRunner()
    definition = tmp_path / "def.json"
    definition.write_text(json.dumps(DEFINITION))
    bundle = tmp_path / "bundle.json"

    built = runner.invoke(app, [
        "bundle", "build", "--def", str(definition),
        "--out", str(bundle), "--secret", "s",
    ])
    assert built.exit_code == 0, built.output
    assert built.output.startswith(f"built {bundle}")

    verified = runner.invoke(app, [
        "bundle", "verify", "--file", str(bundle), "--secret", "s",
    ])
    assert verified.exit_code == 0, verified.output
    assert "verified 1 definitions: claim" in verified.output

    failed = runner.invoke(app, [
        "bundle", "verify", "--file", str(bundle), "--secret", "wrong",
    ])
    assert failed.exit_code == 2
