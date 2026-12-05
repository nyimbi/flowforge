"""Generate runtime-client Zod schemas from flowforge-fastapi OpenAPI.

The source of truth is the FastAPI/Pydantic OpenAPI component schema. This
script keeps the JS runtime client from hand-maintaining response schemas that
can drift from Python router models.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


TARGETS: tuple[tuple[str, str], ...] = (
	("DefSummary", "defSummarySchema"),
	("ListDefsResponse", "listDefsResponseSchema"),
	("InstanceView", "instanceViewSchema"),
	("FireBlockedView", "fireBlockedViewSchema"),
	("FireResultView", "fireResultViewSchema"),
	("NextTransitionView", "nextTransitionViewSchema"),
	("NextEventsView", "nextEventsViewSchema"),
	("ValidateResponse", "validateResponseSchema"),
)


def _repo_root() -> Path:
	for parent in Path(__file__).resolve().parents:
		if (parent / "pyproject.toml").is_file() and (parent / "python").is_dir():
			return parent
	raise SystemExit("could not locate flowforge repo root")


REPO_ROOT = _repo_root()
DEFAULT_OUT = (
	REPO_ROOT
	/ "js"
	/ "flowforge-runtime-client"
	/ "src"
	/ "generated"
	/ "schemas.ts"
)


def _ensure_import_paths() -> None:
	for src in sorted((REPO_ROOT / "python").glob("*/src")):
		path = str(src)
		if path not in sys.path:
			sys.path.insert(0, path)


def _openapi_components() -> dict[str, Any]:
	_ensure_import_paths()
	from fastapi import FastAPI
	from flowforge.ports.types import Principal
	from flowforge_fastapi import (
		StaticPrincipalExtractor,
		StaticTenantResolver,
		mount_routers,
	)

	app = FastAPI(title="flowforge runtime-client schema source")
	mount_routers(
		app,
		principal_extractor=StaticPrincipalExtractor(Principal(user_id="schema-gen")),
		tenant_resolver=StaticTenantResolver("schema-gen"),
		allow_inmemory_idempotency=True,
	)
	return app.openapi()["components"]["schemas"]


def _json(value: object) -> str:
	return json.dumps(value, sort_keys=True)


def _schema_name(ref: str) -> str:
	prefix = "#/components/schemas/"
	if not ref.startswith(prefix):
		raise SystemExit(f"unsupported $ref: {ref}")
	return ref.removeprefix(prefix)


def _schema_const(component: str) -> str:
	for name, const_name in TARGETS:
		if name == component:
			return const_name
	raise SystemExit(f"schema component {component!r} is not a generated target")


def _zod_expr(schema: dict[str, Any]) -> str:
	if "$ref" in schema:
		return _schema_const(_schema_name(str(schema["$ref"])))

	any_of = schema.get("anyOf")
	if isinstance(any_of, list):
		non_null = [item for item in any_of if item.get("type") != "null"]
		has_null = len(non_null) != len(any_of)
		if len(non_null) == 1:
			expr = _zod_expr(non_null[0])
			return f"{expr}.nullable()" if has_null else expr
		parts = ", ".join(_zod_expr(item) for item in non_null)
		expr = f"z.union([{parts}])"
		return f"{expr}.nullable()" if has_null else expr

	enum = schema.get("enum")
	if isinstance(enum, list) and enum:
		return f"z.enum([{', '.join(_json(item) for item in enum)}])"

	schema_type = schema.get("type")
	if schema_type == "string":
		return "z.string()"
	if schema_type == "boolean":
		return "z.boolean()"
	if schema_type == "integer":
		return "z.number().int()"
	if schema_type == "number":
		return "z.number()"
	if schema_type == "null":
		return "z.null()"
	if schema_type == "array":
		prefix_items = schema.get("prefixItems")
		if (
			isinstance(prefix_items, list)
			and schema.get("minItems") == schema.get("maxItems") == len(prefix_items)
		):
			return "z.tuple([" + ", ".join(_zod_expr(item) for item in prefix_items) + "])"
		items = schema.get("items")
		return f"z.array({_zod_expr(items) if isinstance(items, dict) else 'z.unknown()'})"
	if schema_type == "object" or "properties" in schema:
		return _object_expr(schema)
	return "z.unknown()"


def _object_expr(schema: dict[str, Any]) -> str:
	properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
	required = set(schema.get("required", []))
	additional = schema.get("additionalProperties")
	if not properties:
		if isinstance(additional, dict):
			return f"z.record(z.string(), {_zod_expr(additional)})"
		return "z.record(z.string(), z.unknown())"

	lines: list[str] = ["z.object({"]
	for name in sorted(properties):
		prop = properties[name]
		if not isinstance(prop, dict):
			expr = "z.unknown()"
		else:
			expr = _zod_expr(prop)
		if name not in required:
			expr = f"{expr}.optional()"
		lines.append(f"  {_json(name)}: {expr},")
	lines.append("})")
	expr = "\n".join(lines)
	if additional is False:
		return f"{expr}.strict()"
	if additional is True:
		return f"{expr}.catchall(z.unknown())"
	if isinstance(additional, dict):
		return f"{expr}.catchall({_zod_expr(additional)})"
	return expr


def _render(components: dict[str, Any]) -> str:
	missing = [name for name, _ in TARGETS if name not in components]
	if missing:
		raise SystemExit("OpenAPI schema missing components: " + ", ".join(missing))

	lines = [
		"// Generated from flowforge-fastapi OpenAPI components; do not edit by hand.",
		"// Run `pnpm --filter @flowforge/runtime-client gen:schemas` to regenerate.",
		"",
		'import { z } from "zod";',
		"",
	]
	for component, const_name in TARGETS:
		lines.append(f"export const {const_name} = {_zod_expr(components[component])};")
		lines.append("")
	for component, const_name in TARGETS:
		lines.append(f"export type {component} = z.infer<typeof {const_name}>;")
	lines.append("")
	return "\n".join(lines)


def main() -> int:
	parser = argparse.ArgumentParser()
	parser.add_argument("--check", action="store_true", help="fail if generated output drifts")
	parser.add_argument(
		"--out",
		type=Path,
		default=None,
		help="output file path",
	)
	args = parser.parse_args()
	out = Path(os.environ.get("FLOWFORGE_RUNTIME_SCHEMAS_OUT") or args.out or DEFAULT_OUT)

	content = _render(_openapi_components())
	if args.check:
		current = out.read_text(encoding="utf-8") if out.is_file() else ""
		if current != content:
			print(f"runtime-client generated schemas are out of date: {out}", file=sys.stderr)
			print(
				"Run `pnpm --filter @flowforge/runtime-client gen:schemas` and commit the result.",
				file=sys.stderr,
			)
			return 1
		print("runtime-client generated schemas are up to date.")
		return 0
	out.parent.mkdir(parents=True, exist_ok=True)
	out.write_text(content, encoding="utf-8")
	print(f"Generated {out.relative_to(REPO_ROOT)}")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
