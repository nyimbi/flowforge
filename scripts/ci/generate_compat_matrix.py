"""Generate docs/compat-matrix.json from workspace package metadata."""

from __future__ import annotations

import argparse
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUPPORTED = ("3.11", "3.12", "3.13")


def build(root: Path = ROOT) -> dict:
    packages = []
    for pyproject in sorted((root / "python").glob("*/pyproject.toml")):
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        project = data["project"]
        requires = project.get("requires-python", "")
        compatible = [
            version for version in SUPPORTED
            if _contains(requires, version)
        ]
        packages.append({
            "name": project["name"],
            "version": project["version"],
            "requires_python": requires,
            "compat": compatible or ["untested"],
        })
    js = []
    for package_json in sorted((root / "js").glob("*/package.json")):
        data = json.loads(package_json.read_text(encoding="utf-8"))
        js.append({"name": data["name"], "version": data["version"]})
    return {
        "schema_version": 1,
        "generated_by": "scripts/ci/generate_compat_matrix.py",
        "python": list(SUPPORTED),
        "packages": packages,
        "js_packages": js,
    }


def _contains(specifier: str, version: str) -> bool:
    if not specifier:
        return False
    if ">=" in specifier:
        floor = specifier.split(">=", 1)[1].split(",", 1)[0].strip()
        return tuple(map(int, version.split("."))) >= tuple(map(int, floor.split(".")))
    return version in specifier


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "compat-matrix.json")
    args = parser.parse_args()
    document = build()
    args.out.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out} with {len(document['packages'])} packages")


if __name__ == "__main__":
    main()
