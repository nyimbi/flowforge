"""Ratchets for release-readiness dashboard and cacheable check phases."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "audit_2026"))

release_readiness_dashboard = importlib.import_module("release_readiness_dashboard")


def test_check_all_lists_cacheable_phases() -> None:
    result = subprocess.run(
        ["bash", "scripts/check_all.sh", "--list-phases"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    phases = set(result.stdout.splitlines())
    assert phases == {
        "bootstrap",
        "python",
        "security",
        "javascript",
        "generation",
        "release",
        "integration",
    }


def test_dashboard_collects_expected_release_items() -> None:
    items = release_readiness_dashboard.collect_readiness()
    names = {item.name for item in items}

    assert "check-all-cacheable-phases" in names
    assert "jtbd-release-lint" in names
    assert "polish-copy-sidecar" in names
    assert "shipping-package-set" in names
    assert "pypi-artifact-manifest" in names
    assert "external-release-preflight" in names
    assert any(item.name == "jtbd-release-lint" and item.status == "pass" for item in items)


def test_dashboard_outputs_markdown_and_json_payload() -> None:
    items = release_readiness_dashboard.collect_readiness()
    markdown = release_readiness_dashboard.markdown(items)
    payload = release_readiness_dashboard.payload(items)
    encoded = json.dumps(payload)

    assert "# Release Readiness Dashboard" in markdown
    assert "| Gate | Status | Detail | Command |" in markdown
    assert "make audit-2026-jtbd-release-lint" in markdown
    assert "summary" in payload
    assert "items" in payload
    assert "jtbd-release-lint" in encoded


def test_makefile_wires_dashboard_and_cacheable_phase_targets() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    check_all = (ROOT / "scripts" / "check_all.sh").read_text(encoding="utf-8")

    assert ".PHONY: audit-2026-release-readiness-dashboard" in makefile
    assert "scripts/audit_2026/release_readiness_dashboard.py" in makefile
    assert ".PHONY: check-all-phases" in makefile
    for phase in [
        "bootstrap",
        "python",
        "security",
        "javascript",
        "generation",
        "release",
        "integration",
    ]:
        assert f"FLOWFORGE_CHECK_PHASES={phase} bash scripts/check_all.sh" in makefile
    assert "FLOWFORGE_CHECK_PHASES" in check_all
    assert "phase_enabled" in check_all
    assert "Check phases" in check_all
