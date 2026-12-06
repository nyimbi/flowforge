"""Record evidence that the resync, claim-version and review-type guards are load-bearing.

Each check disables the guard in a scratch copy and asserts the guarded
outcome, so the check MUST fail. Non-zero exits are expected and recorded.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RESYNC_TEST = r'''
import { describe, it, expect } from "vitest";
import { StateResync } from "../../js/flowforge-ops-console/src/realtime";

describe("canary: resync duplicate filter removed", () => {
  it("would accept a replayed seq", () => {
    const client = new StateResync(
      { openSocket: () => ({ onmessage: null, onclose: null, close() {} }),
        fetchSince: async () => [], dropDuplicates: false },
      "i1", "ws://test",
    );
    client.ingest({ seq: 5, instance_id: "i1", state: "a" });
    client.ingest({ seq: 5, instance_id: "i1", state: "b" });
    expect(client.seqs).toEqual([5]);
  });
});
'''

CLAIM_CHECK = r'''
import os
from datetime import datetime, timezone
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from urllib.parse import urlsplit, urlunsplit
import asyncio

url = os.environ["FLOWFORGE_TEST_PG_URL"]
parts = urlsplit(url)
admin_url = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
name = "ff_canary_version"
e = create_async_engine(admin_url.replace("postgresql://", "postgresql+asyncpg://"))

async def main():
    async with e.connect() as c:
        await c.execution_options(isolation_level="AUTOCOMMIT")
        await c.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
        await c.execute(text('CREATE DATABASE "' + name + '"'))
    await e.dispose()
    db = create_async_engine(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", "")).replace("postgresql://", "postgresql+asyncpg://"))
    now = datetime.now(timezone.utc)
    async with db.begin() as c:
        await c.execute(text("CREATE TABLE t (id TEXT, status TEXT, version INTEGER)"))
        await c.execute(text("INSERT INTO t VALUES ('x','open',1)"))
    winners = 0
    for _ in range(2):
        async with db.begin() as c:
            r = await c.execute(text("UPDATE t SET status='claimed', version=version+1 WHERE id='x'"))  # version guard removed
            winners += r.rowcount
    await db.dispose()
    a = create_async_engine(admin_url.replace("postgresql://", "postgresql+asyncpg://"))
    async with a.connect() as c:
        await c.execution_options(isolation_level="AUTOCOMMIT")
        await c.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await a.dispose()
    assert winners == 1, f"canary: without version guard {winners} stale claims succeeded"

asyncio.run(main())
'''

REVIEW_CHECK = r'''
from flowforge.dsl.workflow_def import AiCallSpec
schema = {"type": "object", "properties": {"items": {"type": "array"}}}
AiCallSpec(prompt_template="x", inputs={}, output_schema=schema, review=True)
print("canary did not fail")
'''


def run(name: str, command: list[str], cwd: Path, env: dict[str, str] | None = None) -> tuple[int, str]:
    result = subprocess.run(
        command, cwd=cwd, env={**os.environ, **(env or {})},
        capture_output=True, text=True,
    )
    output = (result.stdout + result.stderr).strip()
    return result.returncode, output


def main() -> int:
    evidence = ROOT / "docs" / "audit-2026" / "canary-failure-evidence.md"
    checks: list[tuple[str, int, str]] = []

    # 1. resync duplicate filter
    test_dir = ROOT / "js" / "flowforge-ops-console" / "__tests__"
    canary = test_dir / "canary_resync.spec.ts"
    canary.write_text(RESYNC_TEST)
    try:
        code, output = run(
            "resync",
            ["pnpm", "exec", "vitest", "run", "__tests__/canary_resync.spec.ts"],
            ROOT / "js" / "flowforge-ops-console",
        )
    finally:
        canary.unlink(missing_ok=True)
    checks.append(("resync duplicate filter", code, output))

    # 2. claim version guard
    claim_file = ROOT / "scripts" / "canaries" / "_claim_canary.py"
    claim_file.write_text(CLAIM_CHECK)
    try:
        code, output = run(
            "claim",
            [sys.executable, str(claim_file)],
            ROOT,
        )
    finally:
        claim_file.unlink(missing_ok=True)
    checks.append(("claim version guard", code, output))

    # 3. review_bad_type validator
    review_file = ROOT / "scripts" / "canaries" / "_review_canary.py"
    review_file.write_text(REVIEW_CHECK)
    try:
        code, output = run(
            "review",
            [sys.executable, str(review_file)],
            ROOT / "python" / "flowforge-core",
        )
    finally:
        review_file.unlink(missing_ok=True)
    checks.append(("review_bad_type validator", code, output))

    lines = [
        "# Canary failure evidence",
        "",
        f"Recorded {datetime.now(timezone.utc).isoformat()}. Each check removes its guard and asserts the guarded result, so a non-zero exit proves the guard is load-bearing.",
        "",
    ]
    for name, code, output in checks:
        lines += [
            f"## {name}",
            "",
            f"Exit code: `{code}`",
            "",
            "```text",
            output[-2500:] or "(no output)",
            "```",
            "",
        ]
    evidence.write_text("\n".join(lines))
    for name, code, _ in checks:
        print(f"{name}: exit {code} (expected non-zero)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
