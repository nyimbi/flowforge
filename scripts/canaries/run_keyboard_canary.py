"""Canary: run the modeller keyboard spec with the keydown handler disabled.

The spec must fail, proving the keyboard path is load-bearing. The source is
restored afterwards in a finally block.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "js/flowforge-designer/src/Designer.tsx"
NEEDLE = 'window.addEventListener("keydown", onKeyDown);'
REPLACEMENT = '// canary: global keyboard handler disabled\n\t\t// ' + NEEDLE


def main() -> int:
    original = SOURCE.read_text()
    if NEEDLE not in original:
        raise SystemExit(f"canary: keyboard handler not found in {SOURCE}")
    SOURCE.write_text(original.replace(NEEDLE, REPLACEMENT, 1))
    try:
        result = subprocess.run(
            ["pnpm", "exec", "playwright", "test", "e2e/modeller-keyboard.spec.ts",
             "--reporter=line"],
            cwd=ROOT / "js/flowforge-host-test",
            capture_output=True, text=True,
        )
    finally:
        SOURCE.write_text(original)

    output = (result.stdout + result.stderr).strip()
    evidence = ROOT / "docs/audit-2026/keyboard-canary-evidence.md"
    evidence.write_text("\n".join([
        "# Modeller keyboard canary evidence",
        "",
        f"Recorded {datetime.now(timezone.utc).isoformat()}. The global keydown listener was disabled in `Designer.tsx` and the named e2e spec was re-run; the source was restored immediately afterwards.",
        "",
        f"Exit code: `{result.returncode}` (non-zero expected)",
        "",
        "```text",
        output[-4000:],
        "```",
        "",
    ]))
    print(f"keyboard canary exit {result.returncode} (expected non-zero)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
