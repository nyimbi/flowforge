"""Publish verified PyPI artifacts only after external release evidence exists."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from verify_pypi_artifact_manifest import verify_manifest


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIST_DIR = ROOT / "dist"
DEFAULT_MANIFEST = (
    ROOT / "docs" / "audit-2026" / "external-release-pypi-artifacts-current.json"
)
DEFAULT_EVIDENCE = (
    ROOT / "docs" / "audit-2026" / "external-release-evidence-current.md"
)
NONEMPTY_EVIDENCE_FIELDS = (
    "- `make audit-2026-release-external` result:",
    "- Browser full-stack Playwright:",
    "- PyPI artifact checksum manifest verified against retained `dist/*` artifacts:",
    "- Live Postgres tenant/ordinal index plan:",
    "- Release approver:",
)


@dataclass(frozen=True)
class PublishPlan:
    repository: str
    dist_dir: Path
    manifest_path: Path
    evidence_path: Path
    artifacts: tuple[Path, ...]

    @property
    def command(self) -> list[str]:
        return [
            "uv",
            "run",
            "--with",
            "twine",
            "python",
            "-m",
            "twine",
            "upload",
            "--repository",
            self.repository,
            *[str(path) for path in self.artifacts],
        ]


def _line_value(text: str, prefix: str) -> str | None:
    for line in text.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return None


def validate_external_evidence(path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SystemExit(
            f"external release evidence not found: {path}; run "
            "audit-2026-release-external and retain the completed evidence file"
        ) from exc

    missing: list[str] = []
    for prefix in NONEMPTY_EVIDENCE_FIELDS:
        value = _line_value(text, prefix)
        if not value or value in {"-", "TODO", "TBD", "N/A"}:
            missing.append(prefix)
    if missing:
        raise SystemExit(
            "external release evidence is incomplete; fill these fields before upload:\n  "
            + "\n  ".join(missing)
        )
    if "failed" in text.lower():
        raise SystemExit("external release evidence contains 'failed'; refusing upload")


def _artifact_paths_from_manifest(manifest_path: Path, *, root: Path = ROOT) -> tuple[Path, ...]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise SystemExit("artifact manifest must contain an artifacts list")
    paths: list[Path] = []
    for entry in artifacts:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise SystemExit("artifact manifest entries must include string path values")
        artifact = Path(entry["path"])
        if not artifact.is_absolute():
            artifact = root / artifact
        if not artifact.is_file():
            raise SystemExit(f"manifest artifact missing on disk: {artifact}")
        paths.append(artifact.resolve())
    return tuple(sorted(paths, key=lambda item: item.name))


def build_publish_plan(
    *,
    repository: str,
    dist_dir: Path = DEFAULT_DIST_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
    evidence_path: Path = DEFAULT_EVIDENCE,
) -> PublishPlan:
    dist_dir = dist_dir.resolve()
    manifest_path = manifest_path.resolve()
    evidence_path = evidence_path.resolve()
    validate_external_evidence(evidence_path)
    verify_manifest(dist_dir=dist_dir, manifest_path=manifest_path)
    artifacts = _artifact_paths_from_manifest(manifest_path)
    if not artifacts:
        raise SystemExit("artifact manifest contains no artifacts")
    return PublishPlan(
        repository=repository,
        dist_dir=dist_dir,
        manifest_path=manifest_path,
        evidence_path=evidence_path,
        artifacts=artifacts,
    )


def _has_twine_auth(env: Mapping[str, str] = os.environ) -> bool:
    has_env_auth = bool(env.get("TWINE_USERNAME") and env.get("TWINE_PASSWORD"))
    return has_env_auth or (Path.home() / ".pypirc").is_file()


def _run(argv: list[str]) -> None:
    print("+", " ".join(argv), flush=True)
    subprocess.run(argv, cwd=ROOT, check=True)


def execute_publish(plan: PublishPlan, *, env: Mapping[str, str] = os.environ) -> None:
    if not _has_twine_auth(env):
        raise SystemExit(
            "Twine credentials not found; set both TWINE_USERNAME and "
            "TWINE_PASSWORD or configure ~/.pypirc before --execute"
        )
    _run(plan.command)


def _print_plan(plan: PublishPlan, *, execute: bool) -> None:
    mode = "execute" if execute else "dry-run"
    print(f"pypi-publish: {mode} plan for repository {plan.repository}")
    print(f"  evidence: {plan.evidence_path}")
    print(f"  manifest: {plan.manifest_path}")
    print(f"  dist-dir: {plan.dist_dir}")
    print(f"  artifacts: {len(plan.artifacts)}")
    print("  command: " + " ".join(plan.command))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default="testpypi", help="Twine repository name.")
    parser.add_argument("--dist-dir", type=Path, default=DEFAULT_DIST_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--evidence", type=Path, default=DEFAULT_EVIDENCE)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually run twine upload. Omit for verification-only dry run.",
    )
    args = parser.parse_args(argv)

    plan = build_publish_plan(
        repository=args.repository,
        dist_dir=args.dist_dir,
        manifest_path=args.manifest,
        evidence_path=args.evidence,
    )
    _print_plan(plan, execute=args.execute)
    if args.execute:
        execute_publish(plan)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
