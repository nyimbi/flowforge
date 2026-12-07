"""U23: deterministic bulk forking of shared catalogs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "python" / "flowforge-cli" / "src"))
from flowforge_cli.commands.jtbd_fork import ForkError, bulk_fork  # noqa: E402
from flowforge_cli.main import app  # noqa: E402


def _bundle(tmp_path: Path, name: str, jtbd_id: str) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({
        "project": {"name": name, "package": name, "domain": "x", "version": "1.0.0"},
        "jtbds": [{"id": jtbd_id, "jtbd_id": jtbd_id, "actor": {"role": "user"},
                   "situation": "s", "motivation": "m", "outcome": "o",
                   "success_criteria": ["sc"]}],
    }))
    return path


def test_bulk_fork_deterministic(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    _bundle(source, "a", "a_job")
    _bundle(source, "b", "b_job")
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep-dir").mkdir()
    first = bulk_fork(source, "tenant-1", out)
    assert len(first) == 2
    snapshot = {path.name: path.read_bytes() for path in first}
    bulk_fork(source, "tenant-1", out)
    assert {path.name: path.read_bytes() for path in out.iterdir() if path.is_file()} == snapshot
    payload = json.loads((out / "a.json").read_text())
    assert payload["project"]["tenant_id"] == "tenant-1"
    assert payload["jtbds"][0]["fork_provenance"]["tenant_id"] == "tenant-1"
    assert not list(tmp_path.glob(".*.staging"))


def test_bulk_fork_duplicates_and_empty(tmp_path):
    source = tmp_path / "dupes"
    source.mkdir()
    _bundle(source, "a", "same")
    _bundle(source, "b", "same")
    with pytest.raises(ForkError, match="duplicate jtbd id"):
        bulk_fork(source, "t", tmp_path / "out")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ForkError, match="no JTBD bundles"):
        bulk_fork(empty, "t", tmp_path / "out2")


def test_cli_fork_all(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    _bundle(source, "a", "a_job")
    result = CliRunner().invoke(app, ["jtbd", "fork-all", str(source),
                                      "--tenant", "t1", "--out", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output
    assert "forked 1 bundles" in result.output


def test_replay_accepts_canonical_event_log(tmp_path):
    from typer.testing import CliRunner

    from flowforge.replay.event_log import export_event_log
    from flowforge_cli.main import app

    definition = {
        "key": "d", "version": "1", "subject_kind": "s", "initial_state": "draft",
        "states": [{"name": "draft", "kind": "automatic"},
                   {"name": "done", "kind": "terminal_success"}],
        "transitions": [{"id": "t1", "from_state": "draft", "to_state": "done", "event": "go"}],
    }
    def_path = tmp_path / "def.json"
    def_path.write_text(json.dumps(definition))
    log = export_event_log([{
        "seq": 1, "event": "go", "from_state": "draft", "to_state": "done",
        "occurred_at": "2026-01-01T00:00:00+00:00", "payload": {},
    }], instance_id="i1", def_key="d", def_version="1")
    log_path = tmp_path / "log.json"
    log_path.write_text(json.dumps(log))
    result = CliRunner().invoke(app, ["replay", "--def", str(def_path),
                                      "--event-log", str(log_path)])
    assert result.exit_code == 0, result.output
