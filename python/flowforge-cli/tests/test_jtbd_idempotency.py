"""Unit tests for v0.3.0 W2 / item 6 — router-level idempotency keys.

Covers:

* The chained ``db_migration`` generator emits BOTH the entity-table
  migration and the per-JTBD ``<table>_idempotency_keys`` migration with
  a UNIQUE(tenant_id, idempotency_key) constraint.
* Existing entity-table migration revisions stay byte-identical (the
  W2-introduced suffix only affects the chained idempotency-keys file).
* The new per-JTBD ``idempotency`` generator emits a helper module under
  ``backend/src/<pkg>/<jtbd>/idempotency.py`` and threads
  ``project.idempotency.ttl_hours`` through to the generated
  ``IDEMPOTENCY_TTL_HOURS`` constant. Default ``None`` → 24h.
* The ``domain_router.py.j2`` template enforces the
  ``Idempotency-Key`` header gate (400 / 409 / cached 200) and pulls in
  the helpers from the per-JTBD module.
* Byte-deterministic regen across two pipeline runs even with the
  custom-TTL bundle override.
* The fixture-coverage registry agrees with the generators' ``CONSUMES``
  declarations.
"""

from __future__ import annotations

import compileall
import importlib.util
import sys
from pathlib import Path
from typing import Any

from flowforge_cli.jtbd import generate
from flowforge_cli.jtbd.generators import _fixture_registry, db_migration, idempotency
from flowforge_cli.jtbd.normalize import normalize


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _bundle(ttl_hours: int | None = None) -> dict[str, Any]:
	"""Tiny single-JTBD bundle exercising the idempotency surface."""

	bundle: dict[str, Any] = {
		"project": {
			"name": "idem-demo",
			"package": "idem_demo",
			"domain": "claims",
			"tenancy": "single",
			"languages": ["en"],
			"currencies": ["USD"],
		},
		"shared": {"roles": ["adjuster"], "permissions": []},
		"jtbds": [
			{
				"id": "claim_intake",
				"title": "File a claim",
				"actor": {"role": "policyholder", "external": True},
				"situation": "policyholder needs to file an FNOL",
				"motivation": "recover insured losses",
				"outcome": "claim accepted into triage",
				"success_criteria": ["queued within 24h"],
				"data_capture": [
					{
						"id": "claimant_name",
						"kind": "text",
						"label": "Claimant",
						"required": True,
						"pii": True,
					},
				],
			}
		],
	}
	if ttl_hours is not None:
		bundle["project"]["idempotency"] = {"ttl_hours": ttl_hours}
	return bundle


# ---------------------------------------------------------------------------
# db_migration: chained pair
# ---------------------------------------------------------------------------


def test_db_migration_emits_entity_and_idempotency_keys_pair() -> None:
	"""The W2 db_migration emits two files per JTBD: entity + idempotency_keys."""

	files = generate(_bundle())
	migrations = [
		f
		for f in files
		if f.path.startswith("backend/migrations/versions/")
		and f.path.endswith(".py")
	]
	# exactly two migrations per JTBD: entity-table + chained idempotency_keys
	assert len(migrations) == 2, [f.path for f in migrations]

	(entity,) = [f for f in migrations if "_idempotency_keys" not in f.path]
	(idem,) = [f for f in migrations if f.path.endswith("_idempotency_keys.py")]

	# entity-table migration unchanged surface (still creates the entity table)
	assert "claim_intake" in entity.content
	assert "claim_intake_idempotency_keys" not in entity.content

	# idempotency_keys migration carries the UNIQUE constraint and chains to entity
	assert "UniqueConstraint" in idem.content
	assert '"tenant_id"' in idem.content
	assert '"idempotency_key"' in idem.content
	assert "claim_intake_idempotency_keys" in idem.content
	# down_revision points at the entity-table revision (chained)
	entity_rev = entity.path.split("/")[-1].split("_create_")[0]
	assert f'down_revision = "{entity_rev}"' in idem.content


def test_entity_migration_revision_is_unchanged_byte_for_byte() -> None:
	"""The W2 chained-suffix change must not perturb the entity revision id.

	Revision ids are baked into ``alembic_version`` rows on deployed hosts;
	a hash drift would force every host to fork a re-tag migration.
	"""

	# Reproduce the pre-W2 hash directly: ``sha256("<pkg>:<jtbd>")[:12]``.
	import hashlib

	expected = hashlib.sha256(b"idem_demo:claim_intake").hexdigest()[:12]
	got = db_migration._stable_revision("idem_demo", "claim_intake")
	assert got == expected, f"entity revision drift: expected={expected} got={got}"


def test_idempotency_keys_revision_is_distinct_from_entity() -> None:
	entity_rev = db_migration._stable_revision("idem_demo", "claim_intake")
	idem_rev = db_migration._stable_revision(
		"idem_demo", "claim_intake", suffix="idempotency_keys"
	)
	assert entity_rev != idem_rev


# ---------------------------------------------------------------------------
# idempotency generator
# ---------------------------------------------------------------------------


def test_idempotency_helper_emitted_per_jtbd() -> None:
	files = generate(_bundle())
	(helper,) = [
		f for f in files if f.path == "backend/src/idem_demo/claim_intake/idempotency.py"
	]
	# Constants the router pulls in
	assert "IDEMPOTENCY_TABLE: str = \"idem_demo_claim_intake_idempotency_keys\"" in helper.content
	# Default TTL is 24h
	assert "IDEMPOTENCY_TTL_HOURS: int = 24" in helper.content
	# Helper exposes the three callables the router uses
	assert "fingerprint_request" in helper.content
	assert "check_idempotency_key" in helper.content
	assert "record_idempotency_response" in helper.content
	assert "configure_idempotency_session_factory" in helper.content
	assert "NotImplementedError" not in helper.content


def test_idempotency_ttl_overrides_default() -> None:
	files = generate(_bundle(ttl_hours=48))
	(helper,) = [
		f for f in files if f.path.endswith("/claim_intake/idempotency.py")
	]
	assert "IDEMPOTENCY_TTL_HOURS: int = 48" in helper.content


def test_idempotency_helper_compiles(tmp_path: Path) -> None:
	files = generate(_bundle())
	(helper,) = [
		f for f in files if f.path.endswith("/claim_intake/idempotency.py")
	]
	dst = tmp_path / "idempotency.py"
	dst.write_text(helper.content, encoding="utf-8")
	assert compileall.compile_file(str(dst), quiet=1)


def test_idempotency_helper_replays_from_generated_memory_store(tmp_path: Path) -> None:
	files = generate(_bundle())
	(helper,) = [
		f for f in files if f.path.endswith("/claim_intake/idempotency.py")
	]
	dst = tmp_path / "idempotency.py"
	dst.write_text(helper.content, encoding="utf-8")
	spec = importlib.util.spec_from_file_location("generated_idempotency", dst)
	assert spec is not None and spec.loader is not None
	module = importlib.util.module_from_spec(spec)
	sys.modules[spec.name] = module
	spec.loader.exec_module(module)

	import asyncio

	async def _drive() -> None:
		module.reset_idempotency_store()
		fingerprint = module.fingerprint_request({"event": "submit"})
		miss = await module.check_idempotency_key(
			tenant_id="t",
			idempotency_key="k",
			request_fingerprint=fingerprint,
		)
		assert miss.kind == "miss"
		dupe = await module.check_idempotency_key(
			tenant_id="t",
			idempotency_key="k",
			request_fingerprint=fingerprint,
		)
		assert dupe.kind == "in_flight"
		await module.record_idempotency_response(
			tenant_id="t",
			idempotency_key="k",
			request_fingerprint=fingerprint,
			response_status=200,
			response_body={"state": "review"},
		)
		replay = await module.check_idempotency_key(
			tenant_id="t",
			idempotency_key="k",
			request_fingerprint=fingerprint,
		)
		assert replay.kind == "replay"
		assert replay.response_body == {"state": "review"}

	asyncio.run(_drive())


# ---------------------------------------------------------------------------
# router gate
# ---------------------------------------------------------------------------


def test_router_enforces_idempotency_key_header() -> None:
	files = generate(_bundle())
	(router,) = [
		f for f in files if f.path.endswith("/routers/claim_intake_router.py")
	]
	# Required tokens for the W2b ratchet to pass
	assert "Idempotency-Key" in router.content
	assert "check_idempotency_key" in router.content
	assert "record_idempotency_response" in router.content
	assert "HTTP_400_BAD_REQUEST" in router.content
	assert "HTTP_409_CONFLICT" in router.content
	# Replay surfaces the cached body with the marker
	assert "_idempotent_replay" in router.content


def test_router_requires_host_auth_and_explicit_tenant() -> None:
	files = generate(_bundle())
	(router,) = [
		f for f in files if f.path.endswith("/routers/claim_intake_router.py")
	]
	assert "async def require_principal()" in router.content
	assert "HTTP_401_UNAUTHORIZED" in router.content
	assert 'Header(..., alias="X-Tenant-Id")' in router.content
	assert "instance_id: str | None = None" in router.content
	assert "instance_id=body.instance_id" in router.content
	assert 'Principal(user_id="anonymous"' not in router.content


def test_router_enforces_event_permissions_before_idempotency_claim() -> None:
	files = generate(_bundle())
	(router,) = [
		f for f in files if f.path.endswith("/routers/claim_intake_router.py")
	]
	assert "from ..permissions import has as _role_has_permission" in router.content
	assert 'EVENT_PERMISSIONS: dict[str, tuple[str, ...]] = {' in router.content
	assert '"submit": (' in router.content
	assert '"claim_intake.submit"' in router.content
	assert "def _require_event_permission(event: str, principal: Principal) -> None:" in router.content
	assert "status.HTTP_403_FORBIDDEN" in router.content
	assert "_require_event_permission(body.event, principal)" in router.content
	assert router.content.index("_require_event_permission(body.event, principal)") < router.content.index(
		"check_idempotency_key("
	)


def test_authorization_tests_emitted_per_event_permission() -> None:
	files = generate(_bundle())
	(auth_test,) = [
		f for f in files if f.path.endswith("/claim_intake/test_authorization.py")
	]
	assert 'from idem_demo.routers.claim_intake_router import _require_event_permission' in auth_test.content
	assert '("submit", "claim_intake.submit")' in auth_test.content
	assert "test_event_permission_denies_principal_without_role" in auth_test.content
	assert "test_event_permission_allows_configured_role" in auth_test.content
	assert 'roles=("adjuster",)' in auth_test.content


def test_generated_workflow_adapter_keeps_stable_instance_when_id_supplied() -> None:
	files = generate(_bundle())
	(adapter,) = [
		f for f in files if f.path.endswith("/adapters/claim_intake_adapter.py")
	]
	(service,) = [
		f for f in files if f.path.endswith("/services/claim_intake_service.py")
	]
	assert "_INSTANCES: dict[tuple[str, str], Instance] = {}" in adapter.content
	assert "def configure_runtime_session_factory(" in adapter.content
	assert "SqlAlchemySnapshotStore(" in adapter.content
	assert "await store.fire_and_commit(" in adapter.content
	assert "async def _ensure_workflow_instance_row(" in adapter.content
	assert 'parents[4] / "workflows" / WORKFLOW_KEY / "definition.json"' in adapter.content
	assert "def reset_runtime_state()" in adapter.content
	assert "instance_id: str | None = None" in adapter.content
	assert "new_instance(wd, instance_id=instance_id)" in adapter.content
	assert "_save_instance(instance, tenant_id=tenant_id, instance_id=instance_id)" in adapter.content
	assert "instance_id=instance_id or _payload_instance_id(payload)" in service.content


def test_router_imports_helper_from_per_jtbd_module() -> None:
	files = generate(_bundle())
	(router,) = [
		f for f in files if f.path.endswith("/routers/claim_intake_router.py")
	]
	assert "from ..claim_intake.idempotency import" in router.content


# ---------------------------------------------------------------------------
# determinism
# ---------------------------------------------------------------------------


def test_idempotency_pipeline_is_byte_deterministic() -> None:
	a = generate(_bundle())
	b = generate(_bundle())
	assert [f.path for f in a] == [f.path for f in b]
	for fa, fb in zip(a, b, strict=True):
		assert fa.content == fb.content, f"non-deterministic: {fa.path}"


def test_idempotency_pipeline_is_byte_deterministic_with_custom_ttl() -> None:
	a = generate(_bundle(ttl_hours=72))
	b = generate(_bundle(ttl_hours=72))
	assert [f.path for f in a] == [f.path for f in b]
	for fa, fb in zip(a, b, strict=True):
		assert fa.content == fb.content, f"non-deterministic: {fa.path}"


# ---------------------------------------------------------------------------
# normalize wires through
# ---------------------------------------------------------------------------


def test_normalize_carries_ttl_through_view_model() -> None:
	norm = normalize(_bundle(ttl_hours=12))
	assert norm.project.idempotency_ttl_hours == 12

	norm_default = normalize(_bundle())
	assert norm_default.project.idempotency_ttl_hours is None


# ---------------------------------------------------------------------------
# fixture-registry coverage
# ---------------------------------------------------------------------------


def test_idempotency_consumes_matches_registry() -> None:
	declared = idempotency.CONSUMES
	registered = _fixture_registry.get("idempotency")
	assert tuple(sorted(declared)) == tuple(sorted(registered)), (declared, registered)


def test_db_migration_consumes_matches_registry() -> None:
	declared = db_migration.CONSUMES
	registered = _fixture_registry.get("db_migration")
	assert tuple(sorted(declared)) == tuple(sorted(registered)), (declared, registered)
