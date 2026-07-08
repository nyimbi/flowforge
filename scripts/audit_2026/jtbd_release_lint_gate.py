"""Release-branch JTBD quality and compliance lint gate.

The gate is intentionally branch-aware: feature branches get a cheap no-op,
while main/release/hotfix/version branches run stricter deterministic JTBD
checks before release artifacts are built.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from flowforge_cli._io import load_structured
from flowforge_cli.commands.jtbd_lint import _adapt_to_lint_bundle
from flowforge_jtbd.ai.quality import QualityReport, QualityScorer
from flowforge_jtbd.lint.actors import ActorConsistencyAnalyzer
from flowforge_jtbd.lint.compliance import ComplianceLinterPack
from flowforge_jtbd.lint.lifecycle import LifecycleAnalyzer
from flowforge_jtbd.lint.linter import Linter
from flowforge_jtbd.lint.registry import RuleRegistry
from flowforge_jtbd.lint.results import Issue, LintReport
from flowforge_jtbd.spec import JtbdBundle, JtbdLintSpec


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUALITY_THRESHOLD = 70
DEFAULT_RELEASE_BUNDLES = (
    "examples/building-permit/jtbd-bundle.json",
    "examples/hiring-pipeline/jtbd-bundle.json",
    "examples/insurance_claim/jtbd-bundle.json",
)
BRANCH_ENV_KEYS = (
    "GITHUB_REF_NAME",
    "CI_COMMIT_BRANCH",
    "BRANCH_NAME",
    "BUILDKITE_BRANCH",
)
FORCE_ENV = "FLOWFORGE_JTBD_RELEASE_LINT"
BUNDLE_ENV = "FLOWFORGE_JTBD_RELEASE_BUNDLES"
THRESHOLD_ENV = "FLOWFORGE_JTBD_RELEASE_QUALITY_THRESHOLD"


@dataclass(frozen=True)
class BundleLintResult:
    path: Path
    quality_reports: tuple[QualityReport, ...]
    compliance_report: LintReport

    @property
    def low_quality(self) -> tuple[QualityReport, ...]:
        return tuple(report for report in self.quality_reports if report.low_quality)

    @property
    def compliance_errors(self) -> tuple[Issue, ...]:
        return tuple(self.compliance_report.errors())

    @property
    def compliance_warnings(self) -> tuple[Issue, ...]:
        return tuple(self.compliance_report.warnings())

    @property
    def ok(self) -> bool:
        return (
            not self.low_quality
            and not self.compliance_errors
            and not self.compliance_warnings
        )


@dataclass(frozen=True)
class ReleaseLintSummary:
    branch: str | None
    release_branch: bool
    threshold: int
    bundles: tuple[BundleLintResult, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return all(result.ok for result in self.bundles)


class _NullLifecycle(LifecycleAnalyzer):
    def analyze(self, bundle: JtbdBundle, spec: JtbdLintSpec) -> list[Issue]:
        return []


class _NullActors(ActorConsistencyAnalyzer):
    def analyze(self, bundle: JtbdBundle) -> dict[str, list[Issue]]:
        return {}


def is_release_branch(branch: str | None) -> bool:
    if not branch:
        return False
    normalized = branch.removeprefix("refs/heads/")
    return (
        normalized in {"main", "master"}
        or normalized.startswith("release/")
        or normalized.startswith("release-")
        or normalized.startswith("hotfix/")
        or normalized.startswith("v")
    )


def _env_flag(value: str | None) -> bool | None:
    if value is None or value == "":
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise SystemExit(
        f"{FORCE_ENV} must be one of 1/0, true/false, yes/no, or on/off; got {value!r}"
    )


def current_branch(env: Mapping[str, str] = os.environ) -> str | None:
    for key in BRANCH_ENV_KEYS:
        value = env.get(key)
        if value:
            return value
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    branch = result.stdout.strip()
    return branch or None


def should_run_release_lint(
    *,
    branch: str | None = None,
    force: bool = False,
    env: Mapping[str, str] = os.environ,
) -> bool:
    if force:
        return True
    env_override = _env_flag(env.get(FORCE_ENV))
    if env_override is not None:
        return env_override
    return is_release_branch(branch)


def _env_bundle_specs(env: Mapping[str, str]) -> list[str]:
    raw = env.get(BUNDLE_ENV, "")
    if not raw.strip():
        return []
    specs: list[str] = []
    for chunk in raw.replace(",", os.pathsep).split(os.pathsep):
        spec = chunk.strip()
        if spec:
            specs.append(spec)
    return specs


def release_bundle_paths(
    root: Path = ROOT,
    *,
    specs: Iterable[str] | None = None,
    env: Mapping[str, str] = os.environ,
) -> tuple[Path, ...]:
    configured = list(specs or _env_bundle_specs(env) or DEFAULT_RELEASE_BUNDLES)
    resolved: list[Path] = []
    for spec in configured:
        pattern = Path(spec)
        if not pattern.is_absolute():
            pattern = root / pattern
        matches = sorted(Path(path).resolve() for path in glob.glob(str(pattern)))
        resolved.extend(matches or [pattern.resolve()])
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in resolved:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return tuple(unique)


def quality_threshold(
    *,
    value: int | None = None,
    env: Mapping[str, str] = os.environ,
) -> int:
    if value is not None:
        threshold = value
    else:
        raw = env.get(THRESHOLD_ENV)
        threshold = int(raw) if raw else DEFAULT_QUALITY_THRESHOLD
    if not 0 <= threshold <= 100:
        raise SystemExit(f"quality threshold must be between 0 and 100: {threshold}")
    return threshold


def _compliance_linter() -> Linter:
    return Linter(
        lifecycle=_NullLifecycle(),
        actors=_NullActors(),
        registry=RuleRegistry([ComplianceLinterPack()]),
    )


def _lint_bundle(path: Path, *, threshold: int) -> BundleLintResult:
    if not path.exists():
        raise SystemExit(f"JTBD release lint bundle not found: {path}")
    raw: dict[str, Any] = load_structured(path)
    jtbds = raw.get("jtbds") or []
    if not jtbds:
        raise SystemExit(f"JTBD release lint bundle has no jtbds: {path}")

    scorer = QualityScorer(low_quality_threshold=threshold)
    quality_reports = tuple(scorer.score_sync(spec) for spec in jtbds)
    adapted = _adapt_to_lint_bundle(raw)
    compliance_report = _compliance_linter().lint(adapted)
    return BundleLintResult(
        path=path,
        quality_reports=quality_reports,
        compliance_report=compliance_report,
    )


def run_release_lint(
    *,
    branch: str | None = None,
    force: bool = False,
    root: Path = ROOT,
    bundle_specs: Iterable[str] | None = None,
    threshold: int | None = None,
    env: Mapping[str, str] = os.environ,
) -> ReleaseLintSummary:
    branch_name = branch if branch is not None else current_branch(env)
    release_branch = should_run_release_lint(
        branch=branch_name,
        force=force,
        env=env,
    )
    score_threshold = quality_threshold(value=threshold, env=env)
    if not release_branch:
        return ReleaseLintSummary(
            branch=branch_name,
            release_branch=False,
            threshold=score_threshold,
        )

    paths = release_bundle_paths(root, specs=bundle_specs, env=env)
    if not paths:
        raise SystemExit("JTBD release lint found no bundles to check")
    results = tuple(_lint_bundle(path, threshold=score_threshold) for path in paths)
    return ReleaseLintSummary(
        branch=branch_name,
        release_branch=True,
        threshold=score_threshold,
        bundles=results,
    )


def _issue_payload(issue: Issue) -> dict[str, Any]:
    return issue.model_dump()


def _summary_payload(summary: ReleaseLintSummary) -> dict[str, Any]:
    return {
        "branch": summary.branch,
        "release_branch": summary.release_branch,
        "threshold": summary.threshold,
        "ok": summary.ok,
        "bundles": [
            {
                "path": str(result.path),
                "ok": result.ok,
                "low_quality": [
                    {
                        "jtbd_id": report.jtbd_id,
                        "score": report.score,
                    }
                    for report in result.low_quality
                ],
                "compliance_errors": [
                    _issue_payload(issue) for issue in result.compliance_errors
                ],
                "compliance_warnings": [
                    _issue_payload(issue) for issue in result.compliance_warnings
                ],
            }
            for result in summary.bundles
        ],
    }


def _format_failure(summary: ReleaseLintSummary) -> str:
    lines = [
        "jtbd-release-lint: FAIL",
        f"branch: {summary.branch or '<unknown>'}",
        f"quality threshold: {summary.threshold}",
    ]
    for result in summary.bundles:
        if result.ok:
            continue
        lines.append(f"bundle: {result.path}")
        for report in result.low_quality:
            lines.append(
                f"  low-quality JTBD {report.jtbd_id}: "
                f"{report.score}/100 below {summary.threshold}"
            )
        for issue in result.compliance_errors:
            lines.append(f"  compliance error {issue.rule}: {issue.message}")
        for issue in result.compliance_warnings:
            lines.append(f"  compliance warning {issue.rule}: {issue.message}")
    return "\n".join(lines)


def _print_text(summary: ReleaseLintSummary) -> None:
    if not summary.release_branch:
        print(
            "jtbd-release-lint: skipped "
            f"(branch {summary.branch or '<unknown>'} is not a release branch)"
        )
        return
    if summary.ok:
        print(
            "jtbd-release-lint: passed "
            f"{len(summary.bundles)} bundles at quality threshold {summary.threshold}"
        )
        return
    print(_format_failure(summary))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branch", help="Branch name override for branch-aware gating.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run the release lint even when the branch name is not release-like.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        help=f"Quality threshold, default {DEFAULT_QUALITY_THRESHOLD}.",
    )
    parser.add_argument(
        "--bundle",
        action="append",
        dest="bundles",
        help=(
            "Bundle path or glob to lint. Repeatable. Defaults to the canonical "
            f"release examples, or {BUNDLE_ENV} when set."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Emit machine JSON output.")
    args = parser.parse_args(argv)

    summary = run_release_lint(
        branch=args.branch,
        force=args.force,
        bundle_specs=args.bundles,
        threshold=args.threshold,
    )
    if args.json:
        print(json.dumps(_summary_payload(summary), indent=2, sort_keys=True))
    else:
        _print_text(summary)
    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
