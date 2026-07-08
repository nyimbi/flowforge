"""Ratchets for the branch-aware JTBD release lint gate."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "audit_2026"))

jtbd_release_lint_gate = importlib.import_module("jtbd_release_lint_gate")


def _write_bundle(path: Path, *, jtbds: list[dict]) -> Path:
    path.write_text(
        json.dumps(
            {
                "project": {"name": "release-gate-test"},
                "shared": {"roles": ["operator"]},
                "jtbds": jtbds,
            }
        ),
        encoding="utf-8",
    )
    return path


def _good_jtbd(jtbd_id: str = "release_ready") -> dict:
    return {
        "id": jtbd_id,
        "title": "Release ready workflow",
        "actor": {"role": "operator"},
        "situation": (
            "A release manager needs to certify a generated workflow bundle "
            "before publication."
        ),
        "motivation": (
            "Prevent stale, ambiguous, or compliance-unsafe jobs from reaching "
            "release branches."
        ),
        "outcome": (
            "A reviewed release record exists and a notification was sent "
            "within one hour."
        ),
        "success_criteria": [
            "A release record is created within 10 minutes.",
            "Every required reviewer decision is recorded before publication.",
            "A notification is sent to the release channel within 1 hour.",
        ],
    }


def test_release_branch_detection_covers_main_release_hotfix_and_versions() -> None:
    assert jtbd_release_lint_gate.is_release_branch("main")
    assert jtbd_release_lint_gate.is_release_branch("refs/heads/release/0.6")
    assert jtbd_release_lint_gate.is_release_branch("release-2026-07")
    assert jtbd_release_lint_gate.is_release_branch("hotfix/urgent")
    assert jtbd_release_lint_gate.is_release_branch("v0.6.0")
    assert not jtbd_release_lint_gate.is_release_branch("feature/jtbd-copy")


def test_release_lint_skips_non_release_branch(tmp_path: Path) -> None:
    bundle = _write_bundle(tmp_path / "bundle.json", jtbds=[_good_jtbd()])

    summary = jtbd_release_lint_gate.run_release_lint(
        branch="feature/work",
        root=tmp_path,
        bundle_specs=[str(bundle)],
        env={},
    )

    assert not summary.release_branch
    assert summary.ok
    assert summary.bundles == ()


def test_release_lint_fails_low_quality_bundle(tmp_path: Path) -> None:
    bundle = _write_bundle(
        tmp_path / "bundle.json",
        jtbds=[
            {
                "id": "too_vague",
                "title": "Do thing",
                "actor": {"role": "operator"},
                "situation": "Need thing.",
                "motivation": "Do it.",
                "outcome": "Done.",
                "success_criteria": [],
            }
        ],
    )

    summary = jtbd_release_lint_gate.run_release_lint(
        branch="release/0.6",
        root=tmp_path,
        bundle_specs=[str(bundle)],
        env={},
    )

    assert not summary.ok
    assert summary.bundles[0].low_quality[0].jtbd_id == "too_vague"


def test_release_lint_treats_compliance_warnings_as_failures(tmp_path: Path) -> None:
    jtbd = _good_jtbd()
    jtbd["compliance"] = ["GDPR"]
    bundle = _write_bundle(tmp_path / "bundle.json", jtbds=[jtbd])

    summary = jtbd_release_lint_gate.run_release_lint(
        branch="main",
        root=tmp_path,
        bundle_specs=[str(bundle)],
        env={},
    )

    assert not summary.ok
    assert summary.bundles[0].compliance_warnings


def test_release_lint_treats_compliance_errors_as_failures(tmp_path: Path) -> None:
    jtbd = _good_jtbd()
    jtbd["data_sensitivity"] = ["PHI"]
    bundle = _write_bundle(tmp_path / "bundle.json", jtbds=[jtbd])

    summary = jtbd_release_lint_gate.run_release_lint(
        branch="main",
        root=tmp_path,
        bundle_specs=[str(bundle)],
        env={},
    )

    assert not summary.ok
    assert summary.bundles[0].compliance_errors


def test_release_lint_passes_canonical_examples_when_forced() -> None:
    summary = jtbd_release_lint_gate.run_release_lint(
        force=True,
        branch="feature/local",
        root=ROOT,
        env={},
    )

    assert summary.release_branch
    assert summary.ok
    assert len(summary.bundles) == 3


def test_release_lint_gate_is_wired_into_local_release_gates() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    check_all = (ROOT / "scripts" / "check_all.sh").read_text(encoding="utf-8")

    assert ".PHONY: audit-2026-jtbd-release-lint" in makefile
    assert "scripts/audit_2026/jtbd_release_lint_gate.py" in makefile
    assert "audit-2026-jtbd-release-lint \\" in makefile
    assert "JTBD release branch strict lint gate" in check_all
    assert "make audit-2026-jtbd-release-lint" in check_all
    assert "21/21  Summary" in check_all
