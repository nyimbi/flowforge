"""Plan and apply reviewed domain JTBD package graduation."""

from __future__ import annotations

import argparse
import json
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import jtbd_release_lint_gate


ROOT = Path(__file__).resolve().parents[2]
SIGNOFF_DIR = ROOT / "docs" / "audit-2026" / "domain-graduation"


@dataclass(frozen=True)
class DomainPackage:
    domain: str
    directory: str
    pyproject_path: Path
    bundle_path: Path | None


@dataclass(frozen=True)
class DomainAssessment:
    domain: str
    directory: str
    status: str
    blockers: tuple[str, ...]
    bundle: str | None

    @property
    def ready(self) -> bool:
        return self.status == "ready"


def _load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _workspace_python_members(root: Path) -> tuple[str, ...]:
    metadata = _load_toml(root / "pyproject.toml")
    return tuple(
        member.removeprefix("python/")
        for member in metadata["tool"]["uv"]["workspace"]["members"]
        if member.startswith("python/")
    )


def _package_enabled(pyproject: dict[str, Any]) -> bool:
    return bool(pyproject.get("tool", {}).get("uv", {}).get("package", True))


def _shipping_release_version(root: Path) -> str:
    versions: set[str] = set()
    for directory in _workspace_python_members(root):
        if directory.startswith("flowforge-jtbd-") and directory != "flowforge-jtbd-hub":
            continue
        pyproject = _load_toml(root / "python" / directory / "pyproject.toml")
        if _package_enabled(pyproject):
            version = pyproject.get("project", {}).get("version")
            if isinstance(version, str):
                versions.add(version)
    if len(versions) != 1:
        raise SystemExit(
            "shipping packages must share one release version before domain graduation: "
            + ", ".join(sorted(versions))
        )
    return next(iter(versions))


def discover_domain_packages(root: Path = ROOT) -> tuple[DomainPackage, ...]:
    packages: list[DomainPackage] = []
    for directory in _workspace_python_members(root):
        if not directory.startswith("flowforge-jtbd-") or directory == "flowforge-jtbd-hub":
            continue
        package_root = root / "python" / directory
        bundles = sorted(package_root.glob("src/*/examples/bundle.json"))
        packages.append(
            DomainPackage(
                domain=directory.removeprefix("flowforge-jtbd-"),
                directory=directory,
                pyproject_path=package_root / "pyproject.toml",
                bundle_path=bundles[0] if bundles else None,
            )
        )
    return tuple(sorted(packages, key=lambda item: item.domain))


def _signoff_path(root: Path, domain: str) -> Path:
    if root == ROOT:
        return SIGNOFF_DIR / f"{domain}.json"
    return root / "docs" / "audit-2026" / "domain-graduation" / f"{domain}.json"


def _has_signoff(root: Path, domain: str) -> bool:
    path = _signoff_path(root, domain)
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return bool(payload.get("sme") and payload.get("evidence"))


def _quality_and_compliance_blockers(bundle: Path, *, threshold: int) -> list[str]:
    summary = jtbd_release_lint_gate.run_release_lint(
        branch="domain-graduation",
        force=True,
        root=bundle.parents[4] if len(bundle.parents) > 4 else ROOT,
        bundle_specs=[str(bundle)],
        threshold=threshold,
        env={},
    )
    blockers: list[str] = []
    for result in summary.bundles:
        for report in result.low_quality:
            blockers.append(f"{report.jtbd_id} quality {report.score} < {threshold}")
        blockers.extend(f"compliance error: {issue.message}" for issue in result.compliance_errors)
        blockers.extend(
            f"compliance warning: {issue.message}" for issue in result.compliance_warnings
        )
    return blockers


def assess_domain(
    package: DomainPackage,
    *,
    root: Path = ROOT,
    threshold: int = 70,
    signoff_override: bool = False,
) -> DomainAssessment:
    package_root = root / "python" / package.directory
    pyproject = _load_toml(package.pyproject_path)
    blockers: list[str] = []
    if _package_enabled(pyproject):
        return DomainAssessment(
            domain=package.domain,
            directory=package.directory,
            status="graduated",
            blockers=(),
            bundle=str(package.bundle_path) if package.bundle_path else None,
        )
    if not (package_root / "README.md").is_file():
        blockers.append("README.md missing")
    if not (package_root / "tests" / "test_smoke.py").is_file():
        blockers.append("tests/test_smoke.py missing")
    if package.bundle_path is None or not package.bundle_path.is_file():
        blockers.append("example bundle missing")
    else:
        blockers.extend(_quality_and_compliance_blockers(package.bundle_path, threshold=threshold))
    if not signoff_override and not _has_signoff(root, package.domain):
        blockers.append(f"SME signoff missing: {_signoff_path(root, package.domain)}")
    status = "ready" if not blockers else "blocked"
    return DomainAssessment(
        domain=package.domain,
        directory=package.directory,
        status=status,
        blockers=tuple(blockers),
        bundle=str(package.bundle_path) if package.bundle_path else None,
    )


def assess_domains(
    *,
    root: Path = ROOT,
    domains: Iterable[str] | None = None,
    threshold: int = 70,
) -> tuple[DomainAssessment, ...]:
    wanted = set(domains or [])
    packages = [
        package
        for package in discover_domain_packages(root)
        if not wanted or package.domain in wanted
    ]
    return tuple(
        assess_domain(package, root=root, threshold=threshold) for package in packages
    )


def _replace_line(text: str, prefix: str, replacement: str) -> str:
    lines = text.splitlines()
    replaced = False
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[index] = replacement
            replaced = True
    if not replaced:
        raise SystemExit(f"could not find line starting with {prefix!r}")
    return "\n".join(lines) + "\n"


def graduate_domain(
    *,
    root: Path,
    domain: str,
    sme: str,
    evidence: str,
    threshold: int = 70,
) -> DomainAssessment:
    packages = {package.domain: package for package in discover_domain_packages(root)}
    package = packages.get(domain)
    if package is None:
        raise SystemExit(f"unknown domain package: {domain}")
    assessment = assess_domain(
        package,
        root=root,
        threshold=threshold,
        signoff_override=True,
    )
    if not assessment.ready:
        raise SystemExit(
            f"domain package {domain} is not ready:\n  " + "\n  ".join(assessment.blockers)
        )
    release_version = _shipping_release_version(root)
    text = package.pyproject_path.read_text(encoding="utf-8")
    text = _replace_line(text, "version =", f'version = "{release_version}"')
    text = _replace_line(text, "package =", "package = true")
    package.pyproject_path.write_text(text, encoding="utf-8")
    signoff_path = _signoff_path(root, domain)
    signoff_path.parent.mkdir(parents=True, exist_ok=True)
    signoff_path.write_text(
        json.dumps(
            {
                "domain": domain,
                "directory": package.directory,
                "sme": sme,
                "evidence": evidence,
                "release_version": release_version,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return assess_domain(package, root=root, threshold=threshold)


def _payload(assessments: tuple[DomainAssessment, ...]) -> dict[str, object]:
    return {
        "summary": {
            "ready": sum(1 for item in assessments if item.status == "ready"),
            "blocked": sum(1 for item in assessments if item.status == "blocked"),
            "graduated": sum(1 for item in assessments if item.status == "graduated"),
        },
        "domains": [asdict(item) for item in assessments],
    }


def _print_text(assessments: tuple[DomainAssessment, ...]) -> None:
    for item in assessments:
        print(f"{item.domain}: {item.status}")
        for blocker in item.blockers:
            print(f"  - {blocker}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", action="append", help="Domain slug to report or graduate.")
    parser.add_argument("--threshold", type=int, default=70)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on-blocked", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Flip package=true for one ready domain.")
    parser.add_argument("--sme", help="Named SME reviewer for --apply.")
    parser.add_argument("--evidence", help="Evidence URL/path for --apply.")
    args = parser.parse_args(argv)

    if args.apply:
        if not args.domain or len(args.domain) != 1:
            raise SystemExit("--apply requires exactly one --domain")
        if not args.sme or not args.evidence:
            raise SystemExit("--apply requires --sme and --evidence")
        assessment = graduate_domain(
            root=ROOT,
            domain=args.domain[0],
            sme=args.sme,
            evidence=args.evidence,
            threshold=args.threshold,
        )
        assessments = (assessment,)
    else:
        assessments = assess_domains(
            root=ROOT,
            domains=args.domain,
            threshold=args.threshold,
        )
    if args.json:
        print(json.dumps(_payload(assessments), indent=2, sort_keys=True))
    else:
        _print_text(assessments)
    if args.fail_on_blocked and any(item.status == "blocked" for item in assessments):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
