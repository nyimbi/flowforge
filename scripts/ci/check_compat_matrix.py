"""Fail when docs/compat-matrix.json is stale."""

from __future__ import annotations

import sys
from pathlib import Path

from generate_compat_matrix import ROOT, build


def main() -> int:
    current = build()
    path = ROOT / "docs" / "compat-matrix.json"
    if not path.exists() or path.read_text(encoding="utf-8") != (
        __import__("json").dumps(current, indent=2, sort_keys=True) + "\n"
    ):
        print("compat matrix is stale: run scripts/ci/generate_compat_matrix.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
