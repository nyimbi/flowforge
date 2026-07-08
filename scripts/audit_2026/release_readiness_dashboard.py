"""Summarize FlowForge release readiness gates without rebuilding artifacts."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import check_external_release_preflight
import check_polish_copy_sidecar
import jtbd_release_lint_gate
from package_sets import shipping_packages


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "audit-2026" / "external-release-pypi-artifacts-current.json"
EVIDENCE_TEMPLATE = ROOT / "docs" / "audit-2026" / "external-release-evidence-template.md"


@dataclass(frozen=True)
class ReadinessItem:
    name: str
    status: str
    detail: str
    command: str

    @property
    def blocked(self) -> bool:
        return self.status == "blocked"


def _run_text(argv: list[str]) -> tuple[int, str]:
    result = subprocess.run(
        argv,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    text = (result.stdout + result.stderr).strip()
    return result.returncode, text


def _phase_item() -> ReadinessItem:
    code, text = _run_text(["bash", "scripts/check_all.sh", "--list-phases"])
    phases = [line.strip() for line in text.splitlines() if line.strip()]
    required = {
        "bootstrap",
        "python",
        "security",
        "javascript",
        "generation",
        "release",
        "integration",
    }
    missing = sorted(required - set(phases))
    if code != 0:
        return ReadinessItem(
            name="check-all-cacheable-phases",
            status="blocked",
            detail=f"phase listing failed: {text}",
            command="bash scripts/check_all.sh --list-phases",
        )
    if missing:
        return ReadinessItem(
            name="check-all-cacheable-phases",
            status="blocked",
            detail="missing phases: " + ", ".join(missing),
            command="make check-all-phases",
        )
    return ReadinessItem(
        name="check-all-cacheable-phases",
        status="pass",
        detail="available phases: " + ", ".join(phases),
        command="make check-all-<phase>",
    )


def _jtbd_release_lint_item() -> ReadinessItem:
    summary = jtbd_release_lint_gate.run_release_lint(
        branch="release-readiness-dashboard",
        force=True,
        root=ROOT,
        env={},
    )
    if summary.ok:
        return ReadinessItem(
            name="jtbd-release-lint",
            status="pass",
            detail=(
                f"{len(summary.bundles)} canonical bundles passed "
                f"threshold {summary.threshold}"
            ),
            command="make audit-2026-jtbd-release-lint",
        )
    failing = [str(result.path.relative_to(ROOT)) for result in summary.bundles if not result.ok]
    return ReadinessItem(
        name="jtbd-release-lint",
        status="blocked",
        detail="failing bundles: " + ", ".join(failing),
        command="FLOWFORGE_JTBD_RELEASE_LINT=1 make audit-2026-jtbd-release-lint",
    )


def _sidecar_item() -> ReadinessItem:
    issue = check_polish_copy_sidecar.check_sidecar()
    if issue is None:
        return ReadinessItem(
            name="polish-copy-sidecar",
            status="pass",
            detail="reviewed sidecar metadata is current",
            command="make audit-2026-polish-copy-sidecar",
        )
    return ReadinessItem(
        name="polish-copy-sidecar",
        status="blocked",
        detail=issue,
        command="make audit-2026-polish-copy-sidecar",
    )


def _external_preflight_item() -> ReadinessItem:
    issues = check_external_release_preflight.collect_issues()
    if not issues:
        return ReadinessItem(
            name="external-release-preflight",
            status="pass",
            detail="external prereqs are present; browser execution still runs in the external gate",
            command="make audit-2026-release-external-preflight",
        )
    preview = "; ".join(issues[:3])
    suffix = "" if len(issues) <= 3 else f"; +{len(issues) - 3} more"
    return ReadinessItem(
        name="external-release-preflight",
        status="blocked",
        detail=preview + suffix,
        command="make audit-2026-release-external-preflight",
    )


def _shipping_package_item() -> ReadinessItem:
    packages = shipping_packages()
    if not packages:
        return ReadinessItem(
            name="shipping-package-set",
            status="blocked",
            detail="no PyPI-publishable packages discovered",
            command="make audit-2026-closed-package-coverage",
        )
    return ReadinessItem(
        name="shipping-package-set",
        status="pass",
        detail=f"{len(packages)} PyPI-publishable packages discovered",
        command="make audit-2026-pypi-build",
    )


def _manifest_item() -> ReadinessItem:
    if MANIFEST.is_file():
        return ReadinessItem(
            name="pypi-artifact-manifest",
            status="pass",
            detail=str(MANIFEST.relative_to(ROOT)),
            command="make audit-2026-pypi-artifact-manifest",
        )
    return ReadinessItem(
        name="pypi-artifact-manifest",
        status="warn",
        detail="uploadable dist manifest is absent until the external release build runs",
        command="make audit-2026-pypi-build-dist",
    )


def _evidence_template_item() -> ReadinessItem:
    if EVIDENCE_TEMPLATE.is_file():
        return ReadinessItem(
            name="external-release-evidence-template",
            status="pass",
            detail=str(EVIDENCE_TEMPLATE.relative_to(ROOT)),
            command="docs/audit-2026/external-release-runbook.md",
        )
    return ReadinessItem(
        name="external-release-evidence-template",
        status="blocked",
        detail="evidence template missing",
        command="docs/audit-2026/external-release-runbook.md",
    )


def collect_readiness() -> tuple[ReadinessItem, ...]:
    return (
        _phase_item(),
        _jtbd_release_lint_item(),
        _sidecar_item(),
        _shipping_package_item(),
        _manifest_item(),
        _evidence_template_item(),
        _external_preflight_item(),
    )


def _summary(items: Iterable[ReadinessItem]) -> dict[str, int]:
    counts = {"pass": 0, "warn": 0, "blocked": 0}
    for item in items:
        counts[item.status] = counts.get(item.status, 0) + 1
    return counts


def payload(items: tuple[ReadinessItem, ...]) -> dict[str, object]:
    return {
        "summary": _summary(items),
        "items": [asdict(item) for item in items],
    }


def markdown(items: tuple[ReadinessItem, ...]) -> str:
    counts = _summary(items)
    lines = [
        "# Release Readiness Dashboard",
        "",
        (
            f"Summary: {counts.get('pass', 0)} pass, "
            f"{counts.get('warn', 0)} warn, "
            f"{counts.get('blocked', 0)} blocked."
        ),
        "",
        "| Gate | Status | Detail | Command |",
        "| --- | --- | --- | --- |",
    ]
    for item in items:
        detail = item.detail.replace("\n", " ")
        lines.append(f"| {item.name} | {item.status} | {detail} | `{item.command}` |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown.")
    parser.add_argument(
        "--fail-on-blocked",
        action="store_true",
        help="Exit non-zero when any readiness item is blocked.",
    )
    args = parser.parse_args(argv)

    items = collect_readiness()
    if args.json:
        print(json.dumps(payload(items), indent=2, sort_keys=True))
    else:
        print(markdown(items))
    if args.fail_on_blocked and any(item.blocked for item in items):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
