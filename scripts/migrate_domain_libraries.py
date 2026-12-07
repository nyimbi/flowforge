#!/usr/bin/env python3
"""Apply the forward JTBD library migration to all domain packages.

Every authored descriptor under ``python/flowforge-jtbd-*/src/*/jtbds/``
and every full example bundle (``examples/bundle.json``) is mapped onto the
canonical spec. The YAML manifest in the same examples directory is then
regenerated from the canonical bundle so ``load_bundle()`` returns real
workflow content instead of an id-only index. The operation is idempotent.

Usage::

    uv run python scripts/migrate_domain_libraries.py [--check]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import yaml

from flowforge_jtbd.dsl.migrate import migrate_bundle, migrate_jtbd
from flowforge_jtbd.dsl.spec import JtbdBundle, JtbdSpec

ROOT = Path(__file__).resolve().parents[1]


def _dump_yaml(data: dict[str, Any]) -> str:
	return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120)


def _dump_json(data: dict[str, Any]) -> str:
	return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def _write(path: Path, rendered: str, changed: list[Path], check: bool) -> None:
	if rendered != path.read_text(encoding="utf-8"):
		changed.append(path)
		if not check:
			path.write_text(rendered, encoding="utf-8")


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--check", action="store_true", help="Report drift without writing.")
	args = parser.parse_args()

	changed: list[Path] = []
	errors: list[str] = []
	descriptors = 0
	bundles = 0

	for path in sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/jtbds/*.yaml")):
		descriptors += 1
		try:
			raw = yaml.safe_load(path.read_text(encoding="utf-8"))
			migrated = migrate_jtbd(raw)
			JtbdSpec.model_validate(migrated)
			_write(path, _dump_yaml(migrated), changed, args.check)
		except Exception as exc:  # noqa: BLE001 - report all files then fail
			errors.append(f"{path.relative_to(ROOT)}: {type(exc).__name__}: {exc}")

	for path in sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/examples/bundle.json")):
		bundles += 1
		try:
			raw = json.loads(path.read_text(encoding="utf-8"))
			migrated = migrate_bundle(raw)
			# The package's DOMAIN constant is authoritative; keep the
			# baseline bundle's project.domain aligned with it.
			init_py = path.parent.parent / "__init__.py"
			match = re.search(
				r'DOMAIN(?::\s*str)?\s*=\s*["\']([^"\']+)',
				init_py.read_text(encoding="utf-8"),
			)
			if match:
				migrated["project"]["domain"] = match.group(1)
			# A baseline bundle must declare every role its JTBDs act as,
			# otherwise the linter reports actor_role_undeclared.
			roles = list(migrated["shared"].get("roles") or [])
			seen = set(roles)
			for jtbd in migrated["jtbds"]:
				# Canonical JtbdSpec defaults version="1.0.0"; make the
				# baseline bundle explicit so consumers can pin it.
				jtbd.setdefault("version", "1.0.0")
				for role in [jtbd["actor"]["role"]] + [
					approval["role"] for approval in jtbd.get("approvals", [])
				]:
					if role and role not in seen:
						roles.append(role)
						seen.add(role)
			migrated["shared"]["roles"] = roles
			JtbdBundle.model_validate(migrated)
			_dump = _dump_json(migrated)
			_write(path, _dump, changed, args.check)
			yaml_path = path.with_suffix(".yaml")
			if yaml_path.exists():
				_write(yaml_path, _dump_yaml(migrated), changed, args.check)
		except Exception as exc:  # noqa: BLE001 - report all files then fail
			errors.append(f"{path.relative_to(ROOT)}: {type(exc).__name__}: {exc}")

	print(f"migrate: {descriptors} descriptors, {bundles} bundles, {len(changed)} changed, {len(errors)} errors")
	for error in errors[:20]:
		print("  " + error)
	return 1 if errors or (args.check and changed) else 0


if __name__ == "__main__":
	raise SystemExit(main())
