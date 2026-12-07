"""U21: generated compatibility matrix is complete and deterministic."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
from check_compat_matrix import main as check_main  # noqa: E402
from generate_compat_matrix import _contains, build  # noqa: E402


def test_compat_matrix_is_current():
    assert check_main() == 0
    document = build()
    assert document["schema_version"] == 1
    assert document["python"] == ["3.11", "3.12", "3.13"]
    assert len(document["packages"]) >= 50
    assert all("compat" in item for item in document["packages"])
    assert len(document["js_packages"]) >= 10
    assert json.loads((ROOT / "docs" / "compat-matrix.json").read_text()) == document


def test_python_floor_helper():
    assert _contains(">=3.11", "3.12") is True
    assert _contains(">=3.13", "3.11") is False
    assert _contains("", "3.11") is False
    assert _contains("==3.12", "3.12") is True
