"""U27: generator marker ratchet is real and wired into the gate."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_generated_todo_ratchet_passes_and_is_wired():
    script = ROOT / "scripts/ci/ratchets/no_generated_todo.sh"
    assert script.is_file() and script.read_text().startswith("#!/usr/bin/env bash")
    result = subprocess.run(["bash", str(script)], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] ratchet no_generated_todo.sh" in result.stdout
    gate = (ROOT / "scripts/ci/ratchets/check.sh").read_text()
    assert "no_generated_todo.sh" in gate
