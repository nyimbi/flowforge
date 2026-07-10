"""Ratchets for PyPI publish automation and domain package graduation."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "audit_2026"))

publish_verified_pypi = importlib.import_module("publish_verified_pypi")
domain_package_graduation = importlib.import_module("domain_package_graduation")


def _completed_evidence(path: Path) -> Path:
    path.write_text(
        "\n".join(
            [
                "# evidence",
                "- `make audit-2026-release-external` result: passed",
                "- Browser full-stack Playwright: passed",
                "- PyPI artifact checksum manifest verified against retained `dist/*` artifacts: passed",
                "- Live Postgres tenant/ordinal index plan: passed",
                "- Release approver: Release Manager",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def test_publish_evidence_must_be_completed(tmp_path: Path) -> None:
    evidence = tmp_path / "evidence.md"
    evidence.write_text(
        "- `make audit-2026-release-external` result:\n",
        encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="external release evidence is incomplete"):
        publish_verified_pypi.validate_external_evidence(evidence)


def test_publish_plan_verifies_manifest_and_uses_manifest_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = dist / "flowforge_demo-0.5.0-py3-none-any.whl"
    sdist = dist / "flowforge_demo-0.5.0.tar.gz"
    wheel.write_bytes(b"wheel")
    sdist.write_bytes(b"sdist")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "artifacts": [
                    {"path": str(sdist), "filename": sdist.name},
                    {"path": str(wheel), "filename": wheel.name},
                ]
            }
        ),
        encoding="utf-8",
    )
    evidence = _completed_evidence(tmp_path / "evidence.md")
    calls: list[tuple[Path, Path]] = []

    def fake_verify_manifest(*, dist_dir: Path, manifest_path: Path) -> None:
        calls.append((dist_dir, manifest_path))

    monkeypatch.setattr(publish_verified_pypi, "verify_manifest", fake_verify_manifest)

    plan = publish_verified_pypi.build_publish_plan(
        repository="testpypi",
        dist_dir=dist,
        manifest_path=manifest,
        evidence_path=evidence,
    )

    assert calls == [(dist.resolve(), manifest.resolve())]
    assert plan.artifacts == tuple(sorted([wheel.resolve(), sdist.resolve()], key=lambda p: p.name))
    assert plan.command[:8] == [
        "uv",
        "run",
        "--with",
        "twine",
        "python",
        "-m",
        "twine",
        "upload",
    ]
    assert "--repository" in plan.command
    assert "testpypi" in plan.command


def test_execute_publish_requires_auth_and_runs_twine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = tmp_path / "flowforge_demo-0.5.0-py3-none-any.whl"
    artifact.write_bytes(b"wheel")
    plan = publish_verified_pypi.PublishPlan(
        repository="testpypi",
        dist_dir=tmp_path,
        manifest_path=tmp_path / "manifest.json",
        evidence_path=tmp_path / "evidence.md",
        artifacts=(artifact,),
    )
    commands: list[list[str]] = []
    monkeypatch.setattr(publish_verified_pypi, "_run", lambda argv: commands.append(argv))

    with pytest.raises(SystemExit, match="Twine credentials not found"):
        publish_verified_pypi.execute_publish(plan, env={})
    with pytest.raises(SystemExit, match="Twine credentials not found"):
        publish_verified_pypi.execute_publish(plan, env={"UV_PUBLISH_TOKEN": "token"})
    with pytest.raises(SystemExit, match="Twine credentials not found"):
        publish_verified_pypi.execute_publish(plan, env={"TWINE_PASSWORD": "token"})

    publish_verified_pypi.execute_publish(
        plan,
        env={"TWINE_USERNAME": "__token__", "TWINE_PASSWORD": "token"},
    )
    assert commands == [plan.command]


def _write_domain_fixture(root: Path) -> None:
    (root / "python" / "flowforge-core").mkdir(parents=True)
    (root / "python" / "flowforge-jtbd-insurance" / "src" / "flowforge_jtbd_insurance" / "examples").mkdir(
        parents=True
    )
    (root / "python" / "flowforge-jtbd-insurance" / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        """
[tool.uv.workspace]
members = [
  "python/flowforge-core",
  "python/flowforge-jtbd-insurance",
]
""".lstrip(),
        encoding="utf-8",
    )
    (root / "python" / "flowforge-core" / "pyproject.toml").write_text(
        """
[project]
name = "flowforge"
version = "0.5.2"

[tool.uv]
package = true
""".lstrip(),
        encoding="utf-8",
    )
    package_root = root / "python" / "flowforge-jtbd-insurance"
    (package_root / "pyproject.toml").write_text(
        """
[project]
name = "flowforge-jtbd-insurance"
version = "0.0.1"

[tool.hatch.build.targets.wheel]
packages = ["src/flowforge_jtbd_insurance"]

[tool.uv]
package = false
""".lstrip(),
        encoding="utf-8",
    )
    (package_root / "README.md").write_text("Insurance domain\n", encoding="utf-8")
    (package_root / "tests" / "test_smoke.py").write_text("def test_smoke(): pass\n", encoding="utf-8")
    (package_root / "src" / "flowforge_jtbd_insurance" / "examples" / "bundle.json").write_text(
        json.dumps(
            {
                "project": {"name": "insurance-domain"},
                "shared": {"roles": ["operator"]},
                "jtbds": [
                    {
                        "id": "review_claim",
                        "title": "Review claim",
                        "actor": {"role": "operator"},
                        "situation": "A claims operator needs to review a claim before release.",
                        "motivation": "Prevent incomplete or non-compliant claim decisions.",
                        "outcome": "A reviewed decision record exists and was sent within one hour.",
                        "success_criteria": [
                            "Decision record is created within 10 minutes.",
                            "Reviewer identity is recorded before publication.",
                            "Notification is sent to the claims queue within 1 hour.",
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_domain_graduation_reports_signoff_blocker_and_apply_flips_package(
    tmp_path: Path,
) -> None:
    _write_domain_fixture(tmp_path)
    package = domain_package_graduation.discover_domain_packages(tmp_path)[0]

    blocked = domain_package_graduation.assess_domain(package, root=tmp_path)
    assert blocked.status == "blocked"
    assert any("SME signoff missing" in blocker for blocker in blocked.blockers)

    graduated = domain_package_graduation.graduate_domain(
        root=tmp_path,
        domain="insurance",
        sme="A. Reviewer",
        evidence="https://example.test/evidence",
    )

    pyproject = (tmp_path / "python" / "flowforge-jtbd-insurance" / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    signoff = json.loads(
        (
            tmp_path
            / "docs"
            / "audit-2026"
            / "domain-graduation"
            / "insurance.json"
        ).read_text(encoding="utf-8")
    )
    assert graduated.status == "graduated"
    assert 'version = "0.5.2"' in pyproject
    assert "package = true" in pyproject
    assert signoff["sme"] == "A. Reviewer"


def test_release_automation_make_targets_and_docs_are_wired() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    publishing = (ROOT / "docs" / "release" / "PUBLISHING.md").read_text(encoding="utf-8")

    assert ".PHONY: audit-2026-pypi-publish-plan" in makefile
    assert ".PHONY: audit-2026-pypi-publish-test" in makefile
    assert ".PHONY: audit-2026-pypi-publish" in makefile
    assert "scripts/audit_2026/publish_verified_pypi.py" in makefile
    assert ".PHONY: audit-2026-domain-graduation" in makefile
    assert "scripts/audit_2026/domain_package_graduation.py --json" in makefile
    assert "make audit-2026-pypi-publish-plan" in publishing
    assert "publish_verified_pypi.py" in publishing
    assert "make audit-2026-domain-graduation" in publishing
    assert "domain_package_graduation.py" in publishing
