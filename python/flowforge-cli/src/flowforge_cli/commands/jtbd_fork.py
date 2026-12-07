"""``flowforge jtbd fork`` — create a tenant-scoped copy of an upstream JTBD library.

Per evolution.md §3.2 and jtbd-editor-arch.md §1.3.

Fork semantics
--------------
* Loads an upstream JTBD bundle (JSON or YAML file).
* Stamps each JTBD with ``forked_from`` provenance (upstream package, version,
  file path) so pull-from-upstream can compute a diff later.
* Sets ``tenant_id`` on the bundle's project block.
* Writes the forked bundle to ``--out`` (default: ``<cwd>/<tenant>_fork/jtbd_bundle.json``).

Required permission: ``jtbd.fork``  (see JTBD_FORK_PERMISSION constant below).
"""

from __future__ import annotations

import copy
import shutil
import hashlib
import json
from pathlib import Path
from typing import Any

import typer

from .._io import load_structured, write_json

#: SpiceDB / RBAC permission name for forking.  Seeds via
#: ``register_permission(JTBD_FORK_PERMISSION, "Fork upstream JTBD libraries")``.
JTBD_FORK_PERMISSION = "jtbd.fork"


def register(app: typer.Typer) -> None:
	app.command("fork", help="Fork an upstream JTBD library into a tenant-scoped copy.")(jtbd_fork_cmd)
	app.command("fork-all", help="Fork every JTBD bundle in a directory for one tenant.")(fork_all_cmd)


def jtbd_fork_cmd(
	upstream: Path = typer.Argument(
		...,
		exists=True,
		dir_okay=False,
		help="Path to the upstream JTBD bundle file (JSON or YAML).",
	),
	tenant: str = typer.Option(..., "--tenant", help="Destination tenant id."),
	out: Path | None = typer.Option(
		None,
		"--out",
		help="Output path for the forked bundle (default: <cwd>/<tenant>_fork/jtbd_bundle.json).",
	),
) -> None:
	"""Fork *upstream* JTBD library into a tenant-scoped copy.

	Each JTBD in the bundle gets a ``forked_from`` provenance block so
	``flowforge jtbd pull-upstream`` can produce a unified diff later.
	The required RBAC permission is ``jtbd.fork``.
	"""

	assert upstream is not None, "upstream bundle file is required"
	assert tenant, "--tenant <id> is required"

	bundle = load_structured(upstream)

	# Compute a content hash of the upstream bundle for provenance tracking.
	upstream_bytes = json.dumps(bundle, sort_keys=True).encode()
	spec_hash = "sha256:" + hashlib.sha256(upstream_bytes).hexdigest()

	upstream_version = (bundle.get("project") or {}).get("version", "unknown")
	upstream_name = (bundle.get("project") or {}).get("name") or upstream.stem

	forked = _fork_bundle(bundle, tenant=tenant, upstream_name=upstream_name,
						   upstream_version=upstream_version, spec_hash=spec_hash,
						   upstream_path=str(upstream))

	dst = out or Path.cwd() / f"{tenant}_fork" / "jtbd_bundle.json"
	write_json(dst, forked)

	forked_ids = [j["id"] for j in forked.get("jtbds", [])]
	typer.echo(
		f"forked {upstream_name}@{upstream_version} → {dst} "
		f"(tenant={tenant}, {len(forked_ids)} jtbds)"
	)
	for jid in forked_ids:
		typer.echo(f"  + {jid}")
	typer.echo(f"spec_hash: {spec_hash}")
	typer.echo(f"permission required: {JTBD_FORK_PERMISSION}")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fork_bundle(
	bundle: dict[str, Any],
	*,
	tenant: str,
	upstream_name: str,
	upstream_version: str,
	spec_hash: str,
	upstream_path: str,
) -> dict[str, Any]:
	"""Return a deep copy of *bundle* with tenant provenance added."""

	forked = copy.deepcopy(bundle)

	# Stamp the project block.
	project: dict[str, Any] = forked.setdefault("project", {})
	project["tenant_id"] = tenant
	project.setdefault("version", upstream_version)

	# Provenance for the whole library fork.
	forked.setdefault("fork_metadata", {}).update({
		"tenant_id": tenant,
		"forked_from": {
			"name": upstream_name,
			"version": upstream_version,
			"spec_hash": spec_hash,
			"source_path": upstream_path,
		},
		"pull_upstream_enabled": True,
	})

	# Stamp each JTBD spec with its upstream provenance.
	for jtbd in forked.get("jtbds", []):
		jtbd.setdefault("fork_provenance", {}).update({
			"tenant_id": tenant,
			"parent_library": upstream_name,
			"parent_version": upstream_version,
			"parent_spec_hash": spec_hash,
		})

	return forked


class ForkError(RuntimeError):
    """Raised before any file is written when the catalog cannot be forked."""


def bulk_fork(source: Path, tenant: str, out_dir: Path) -> list[Path]:
    """Fork every JSON/YAML bundle in *source* into *out_dir* deterministically."""
    sources = sorted([
        path for path in source.iterdir()
        if path.is_file() and path.suffix.lower() in {".json", ".yaml", ".yml"}
    ])
    if not sources:
        raise ForkError("no JTBD bundles found")
    seen: set[str] = set()
    payloads: list[tuple[Path, dict[str, Any]]] = []
    for path in sources:
        bundle = load_structured(path)
        ids = [str(item.get("id", "")) for item in bundle.get("jtbds", [])]
        for jtbd_id in ids:
            if jtbd_id in seen:
                raise ForkError(f"duplicate jtbd id: {jtbd_id}")
            seen.add(jtbd_id)
        payloads.append((path, bundle))

    staging = out_dir.parent / f".{out_dir.name}.staging"
    staging.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    try:
        for path, bundle in payloads:
            upstream_bytes = json.dumps(bundle, sort_keys=True).encode()
            spec_hash = "sha256:" + hashlib.sha256(upstream_bytes).hexdigest()
            project = bundle.get("project") or {}
            forked = _fork_bundle(
                bundle, tenant=tenant,
                upstream_name=project.get("name") or path.stem,
                upstream_version=project.get("version", "unknown"),
                spec_hash=spec_hash, upstream_path=str(path),
            )
            destination = staging / f"{path.stem}.json"
            write_json(destination, forked)
            written.append(destination)
        if out_dir.exists():
            for old in out_dir.iterdir():
                if old.is_file():
                    old.unlink()
        else:
            out_dir.mkdir(parents=True, exist_ok=True)
        for destination in written:
            (out_dir / destination.name).write_bytes(destination.read_bytes())
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return [out_dir / item.name for item in written]


def fork_all_cmd(
    source: Path = typer.Argument(..., exists=True, file_okay=False,
                                  help="Directory of JTBD bundles to fork."),
    tenant: str = typer.Option(..., "--tenant", help="Destination tenant id."),
    out: Path = typer.Option(..., "--out", help="Output directory."),
) -> None:
    """Fork all bundles under *source* for *tenant* into *out*."""
    assert tenant, "--tenant <id> is required"
    written = bulk_fork(source, tenant, out)
    typer.echo(f"forked {len(written)} bundles into {out} (tenant={tenant})")
    for path in written:
        typer.echo(f"  + {path.name}")
