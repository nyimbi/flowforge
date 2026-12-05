"""HTTP runtime router round-trip tests.

Drive the engine through ``POST /instances`` + ``POST /instances/{id}/events``
+ ``GET /instances/{id}`` using ``httpx.ASGITransport``.
"""

from __future__ import annotations

import asyncio
import hmac
import json
from base64 import urlsafe_b64encode
from hashlib import sha256
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request, status

from flowforge_fastapi import (
	CookiePrincipalExtractor,
	ConfigError,
	FileWorkflowDefRegistry,
	InstanceStore,
	StaticPrincipalExtractor,
	StaticTenantResolver,
	WorkflowDefRegistry,
	get_instance_store,
	get_registry,
	mount_routers,
	reset_state,
)
from flowforge_fastapi.protocols import OptimisticSnapshotStore, RuntimeUnitOfWork
from flowforge_fastapi.auth import (
	PrincipalExtractor,
	csrf_protect,
	csrf_cookie_name,
	csrf_header_name,
	issue_csrf_token,
	resolve_principal_extractor,
	resolve_tenant_resolver,
)
from flowforge_fastapi.router_runtime import _fire_with_unit_of_work
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.ports.types import Principal


pytestmark = pytest.mark.asyncio


PREFIX = "/api/v1/workflows"


def _idem(key: str) -> dict[str, str]:
	return {"Idempotency-Key": f"test-{key}"}


async def test_create_then_fire_round_trip(client: httpx.AsyncClient) -> None:
	# 1. create
	create_resp = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim", "tenant_id": "t-1"},
		headers=_idem("create-round-trip"),
	)
	assert create_resp.status_code == 201, create_resp.text
	instance = create_resp.json()
	assert instance["state"] == "intake"
	assert instance["def_key"] == "demo_claim"
	instance_id = instance["id"]

	# 2. fire submit -> review
	fire_resp = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "submit", "tenant_id": "t-1"},
		headers=_idem("submit-round-trip"),
	)
	assert fire_resp.status_code == 200, fire_resp.text
	body = fire_resp.json()
	assert body["new_state"] == "review"
	assert body["matched_transition_id"] == "submit"
	assert body["instance"]["context"]["submitted"] is True
	assert any(k.endswith(".transitioned") for k in body["audit_event_kinds"])

	# 3. read snapshot
	read_resp = await client.get(f"{PREFIX}/instances/{instance_id}")
	assert read_resp.status_code == 200
	snapshot = read_resp.json()
	assert snapshot["state"] == "review"
	assert snapshot["history"], "history should record the transition"

	# 4. fire approve -> terminal
	approve_resp = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "approve"},
		headers=_idem("approve-round-trip"),
	)
	assert approve_resp.status_code == 200
	approve_body = approve_resp.json()
	assert approve_body["new_state"] == "approved"
	assert approve_body["terminal"] is True


async def test_create_unknown_def_returns_404(client: httpx.AsyncClient) -> None:
	resp = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "no_such_workflow"},
		headers=_idem("unknown-def"),
	)
	assert resp.status_code == 404


async def test_fire_unknown_instance_returns_404(client: httpx.AsyncClient) -> None:
	resp = await client.post(
		f"{PREFIX}/instances/does-not-exist/events",
		json={"event": "submit"},
		headers=_idem("unknown-instance"),
	)
	assert resp.status_code == 404


async def test_get_unknown_instance_returns_404(client: httpx.AsyncClient) -> None:
	resp = await client.get(f"{PREFIX}/instances/does-not-exist")
	assert resp.status_code == 404


async def test_get_unknown_def_version_returns_404(client: httpx.AsyncClient) -> None:
	resp = await client.get(f"{PREFIX}/defs/demo_claim", params={"version": "9.9.9"})
	assert resp.status_code == 404


async def test_fire_unmatched_event_keeps_state(client: httpx.AsyncClient) -> None:
	create = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim"},
		headers=_idem("unmatched-create"),
	)
	instance_id = create.json()["id"]
	# 'approve' from intake doesn't match any transition (intake->review only).
	resp = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "approve"},
		headers=_idem("unmatched-approve"),
	)
	assert resp.status_code == 200
	body = resp.json()
	assert body["matched_transition_id"] is None
	assert body["new_state"] == "intake"
	assert body["terminal"] is False


async def test_runtime_requires_idempotency_key(client: httpx.AsyncClient) -> None:
	resp = await client.post(f"{PREFIX}/instances", json={"def_key": "demo_claim"})
	assert resp.status_code == 400
	assert resp.json()["detail"] == "Idempotency-Key header is required"


async def test_create_instance_replays_idempotency_key(client: httpx.AsyncClient) -> None:
	headers = _idem("create-replay")
	first = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim"},
		headers=headers,
	)
	assert first.status_code == 201, first.text
	replay = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim"},
		headers=headers,
	)
	assert replay.status_code == 201, replay.text
	assert replay.headers["X-Idempotent-Replay"] == "1"
	assert replay.json() == first.json()

	conflict = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim", "instance_id": "different-body"},
		headers=headers,
	)
	assert conflict.status_code == 409


async def test_fire_event_replays_idempotency_key(client: httpx.AsyncClient) -> None:
	create = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim"},
		headers=_idem("fire-replay-create"),
	)
	instance_id = create.json()["id"]
	headers = _idem("fire-replay-submit")
	first = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "submit"},
		headers=headers,
	)
	assert first.status_code == 200, first.text
	replay = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "submit"},
		headers=headers,
	)
	assert replay.status_code == 200, replay.text
	assert replay.headers["X-Idempotent-Replay"] == "1"
	assert replay.json() == first.json()

	conflict = await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "approve"},
		headers=headers,
	)
	assert conflict.status_code == 409


async def test_designer_endpoints_list_and_validate(
	client: httpx.AsyncClient,
	claim_workflow_def: WorkflowDef,
) -> None:
	resp = await client.get(f"{PREFIX}/defs")
	assert resp.status_code == 200
	rows = resp.json()["defs"]
	assert any(r["key"] == "demo_claim" for r in rows)

	get_one = await client.get(f"{PREFIX}/defs/demo_claim")
	assert get_one.status_code == 200
	assert get_one.json()["key"] == "demo_claim"

	# A bad definition (unreachable state) should produce a structured report.
	bad = claim_workflow_def.model_dump(mode="json", exclude_none=True)
	bad["states"].append({"name": "ghost", "kind": "manual_review"})
	validate = await client.post(
		f"{PREFIX}/defs/validate",
		json={"definition": bad},
	)
	assert validate.status_code == 200
	report = validate.json()
	assert report["ok"] is False
	assert any("ghost" in e for e in report["errors"])


async def test_designer_catalog_lists_subjects(client: httpx.AsyncClient) -> None:
	resp = await client.get(f"{PREFIX}/catalog")
	assert resp.status_code == 200
	catalog = resp.json()
	assert "claim" in catalog["subjects"]
	subj = catalog["subjects"]["claim"]
	assert "intake" in subj["states"]


async def test_designer_validate_reports_schema_exception(
	client: httpx.AsyncClient,
) -> None:
	resp = await client.post(
		f"{PREFIX}/defs/validate",
		json={"definition": {"key": "bad"}, "strict": True},
	)
	assert resp.status_code == 200
	body = resp.json()
	assert body["ok"] is False
	assert body["errors"]


async def test_designer_catalog_deduplicates_definition_versions(
	claim_workflow_def: WorkflowDef,
) -> None:
	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)
	get_registry().register(claim_workflow_def.model_copy(update={"version": "2.0.0"}))

	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=StaticPrincipalExtractor(
			Principal(user_id="alice", roles=("staff",))
		),
		tenant_resolver=StaticTenantResolver("t-1"),
	)
	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		resp = await ac.get(f"{PREFIX}/catalog")
	assert resp.status_code == 200
	assert list(resp.json()["subjects"].keys()).count("claim") == 1


async def test_file_registry_persists_definitions_and_sorts_versions(
	claim_workflow_def: WorkflowDef,
	tmp_path,
) -> None:
	registry = FileWorkflowDefRegistry(tmp_path / "defs")
	registry.register(claim_workflow_def.model_copy(update={"version": "1.9.0"}))
	registry.register(claim_workflow_def.model_copy(update={"version": "1.10.0"}))

	assert registry.get("demo_claim").version == "1.10.0"

	reloaded = FileWorkflowDefRegistry(tmp_path / "defs")
	assert reloaded.get("demo_claim").version == "1.10.0"
	assert reloaded.get("demo_claim", "1.9.0").version == "1.9.0"


async def test_principal_extractor_is_pluggable(
	claim_workflow_def: WorkflowDef,
) -> None:
	"""Plug in a custom extractor that reads X-User and rejects guests."""

	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	class HeaderExtractor:
		async def __call__(self, request: Request) -> Principal:
			user = request.headers.get("X-User")
			if not user:
				raise HTTPException(
					status_code=status.HTTP_401_UNAUTHORIZED,
					detail="no X-User header",
				)
			return Principal(user_id=user, roles=("staff",))

	extractor: PrincipalExtractor = HeaderExtractor()
	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=extractor,
		tenant_resolver=StaticTenantResolver("t-1"),
	)

	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		# missing header -> 401
		anon = await ac.post(f"{PREFIX}/instances", json={"def_key": "demo_claim"})
		assert anon.status_code == 401

		# with header -> 201
		ok = await ac.post(
			f"{PREFIX}/instances",
			json={"def_key": "demo_claim"},
			headers={"X-User": "bob", **_idem("pluggable-auth-create")},
		)
		assert ok.status_code == 201


async def test_mount_routers_requires_explicit_auth_and_tenant(
	claim_workflow_def: WorkflowDef,
) -> None:
	"""Production mounting must not silently install static auth/tenant defaults."""

	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	with pytest.raises(ConfigError, match="principal_extractor is required"):
		mount_routers(FastAPI(), allow_inmemory_idempotency=True, prefix=PREFIX)

	with pytest.raises(ConfigError, match="tenant_resolver is required"):
		mount_routers(
			FastAPI(),
			allow_inmemory_idempotency=True,
			prefix=PREFIX,
			principal_extractor=StaticPrincipalExtractor(
				Principal(user_id="alice", roles=("staff",))
			),
		)


async def test_auth_resolver_test_defaults_are_explicit() -> None:
	principal_extractor = resolve_principal_extractor(
		None,
		allow_test_defaults=True,
		surface="test",
	)
	tenant_resolver = resolve_tenant_resolver(
		None,
		allow_test_defaults=True,
		surface="test",
	)
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [],
	}
	req = Request(scope=scope)
	principal = await principal_extractor(req)
	assert principal.user_id == "system"
	assert await tenant_resolver(req, principal) == "default"


async def test_static_tenant_resolver_rejects_empty_tenant() -> None:
	with pytest.raises(ConfigError, match="non-empty tenant_id"):
		StaticTenantResolver("")


async def test_runtime_uses_resolved_tenant_not_request_body(
	claim_workflow_def: WorkflowDef,
) -> None:
	"""Tenant authority comes from host wiring; body tenant_id is ignored."""

	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	class HeaderExtractor:
		async def __call__(self, request: Request) -> Principal:
			user = request.headers.get("X-User")
			if not user:
				raise HTTPException(
					status_code=status.HTTP_401_UNAUTHORIZED,
					detail="no X-User header",
				)
			return Principal(user_id=user, roles=("staff",))

	class HeaderTenantResolver:
		async def __call__(self, request: Request, principal: Principal) -> str:
			tenant = request.headers.get("X-Tenant")
			if not tenant:
				raise HTTPException(
					status_code=status.HTTP_401_UNAUTHORIZED,
					detail="no X-Tenant header",
				)
			return tenant

	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=HeaderExtractor(),
		tenant_resolver=HeaderTenantResolver(),
	)
	hub = app.state.flowforge_events_hub
	queue = await hub.subscribe()

	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		create = await ac.post(
			f"{PREFIX}/instances",
			json={
				"def_key": "demo_claim",
				"tenant_id": "attacker-body-tenant",
				"instance_id": "tenant-proof",
			},
			headers={
				"X-User": "alice",
				"X-Tenant": "tenant-a",
				**_idem("tenant-proof-create"),
			},
		)
		assert create.status_code == 201, create.text
		created = await asyncio.wait_for(queue.get(), timeout=1.0)
		assert created["tenant_id"] == "tenant-a"

		cross_read = await ac.get(
			f"{PREFIX}/instances/tenant-proof",
			headers={"X-User": "bob", "X-Tenant": "tenant-b"},
		)
		assert cross_read.status_code == 404

		fire = await ac.post(
			f"{PREFIX}/instances/tenant-proof/events",
			json={"event": "submit", "tenant_id": "attacker-body-tenant"},
			headers={
				"X-User": "alice",
				"X-Tenant": "tenant-a",
				**_idem("tenant-proof-submit"),
			},
		)
		assert fire.status_code == 200, fire.text
		changed = await asyncio.wait_for(queue.get(), timeout=1.0)
		assert changed["tenant_id"] == "tenant-a"

		cross_fire = await ac.post(
			f"{PREFIX}/instances/tenant-proof/events",
			json={"event": "approve"},
			headers={
				"X-User": "bob",
				"X-Tenant": "tenant-b",
				**_idem("tenant-proof-cross-fire"),
			},
		)
		assert cross_fire.status_code == 404

	await hub.unsubscribe(queue)


async def test_runtime_rejects_empty_resolved_tenant(
	claim_workflow_def: WorkflowDef,
) -> None:
	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	class EmptyTenantResolver:
		async def __call__(self, request: Request, principal: Principal) -> str:
			_ = request, principal
			return ""

	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=StaticPrincipalExtractor(
			Principal(user_id="alice", roles=("staff",))
		),
		tenant_resolver=EmptyTenantResolver(),
	)
	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		resp = await ac.post(
			f"{PREFIX}/instances",
			json={"def_key": "demo_claim"},
			headers=_idem("empty-tenant-create"),
		)
	assert resp.status_code == 401


async def test_fire_returns_409_when_definition_disappears(
	claim_workflow_def: WorkflowDef,
) -> None:
	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	store = get_instance_store()
	instance = new_instance(claim_workflow_def)
	await store.create_instance(
		instance,
		workflow_def=claim_workflow_def,
		tenant_id="t-1",
	)

	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=StaticPrincipalExtractor(
			Principal(user_id="alice", roles=("staff",))
		),
		tenant_resolver=StaticTenantResolver("t-1"),
	)
	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		resp = await ac.post(
			f"{PREFIX}/instances/{instance.id}/events",
			json={"event": "submit"},
			headers=_idem("missing-def-submit"),
		)
	assert resp.status_code == 409


async def test_csrf_protection_enforced_when_enabled(
	claim_workflow_def: WorkflowDef,
) -> None:
	"""When ``require_csrf=True`` mutations need cookie + header to match."""

	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	app = FastAPI()
	# Tiny side endpoint that issues the CSRF cookie so we can read it.
	from fastapi.responses import JSONResponse

	@app.get("/_bootstrap")
	async def bootstrap() -> JSONResponse:
		response = JSONResponse({"token": ""})
		# E-41 / FA-02: dev_mode=True is required to opt out of the
		# Secure cookie default — the ASGI test transport uses plain
		# http://testserver which would otherwise drop the cookie.
		token = issue_csrf_token(response, secure=False, dev_mode=True)
		response.body = JSONResponse({"token": token}).body
		# JSONResponse caches Content-Length on render; recompute.
		response.headers["content-length"] = str(len(response.body))
		return response

	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=StaticPrincipalExtractor(
			Principal(user_id="alice", roles=("staff",))
		),
		tenant_resolver=StaticTenantResolver("t-1"),
		require_csrf=True,
	)

	transport = httpx.ASGITransport(app=app)
	async with httpx.AsyncClient(
		transport=transport, base_url="http://testserver"
	) as ac:
		# without CSRF -> 403
		denied = await ac.post(f"{PREFIX}/instances", json={"def_key": "demo_claim"})
		assert denied.status_code == 403

		# bootstrap to receive cookie
		boot = await ac.get("/_bootstrap")
		assert boot.status_code == 200
		token = boot.json()["token"]
		assert ac.cookies.get(csrf_cookie_name) == token

		# with matching header -> 201
		ok = await ac.post(
			f"{PREFIX}/instances",
			json={"def_key": "demo_claim"},
			headers={csrf_header_name: token, **_idem("csrf-create")},
		)
		assert ok.status_code == 201


async def test_issue_csrf_token_requires_dev_mode_for_insecure_cookie() -> None:
	from fastapi.responses import JSONResponse

	with pytest.raises(ConfigError, match="secure=False"):
		issue_csrf_token(JSONResponse({}), secure=False)


async def test_csrf_protect_exempts_idempotent_methods() -> None:
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [],
	}
	await csrf_protect(Request(scope=scope))


async def test_openapi_documents_runtime_wiring_and_write_headers(
	claim_workflow_def: WorkflowDef,
) -> None:
	reset_state()
	from flowforge import config as ff_config

	ff_config.reset_to_fakes()
	get_registry().register(claim_workflow_def)

	app = FastAPI()
	mount_routers(app, allow_inmemory_idempotency=True,
		prefix=PREFIX,
		principal_extractor=StaticPrincipalExtractor(
			Principal(user_id="alice", roles=("staff",))
		),
		tenant_resolver=StaticTenantResolver("t-1"),
		require_csrf=True,
	)

	schema = app.openapi()
	create = schema["paths"][f"{PREFIX}/instances"]["post"]
	params = {param["name"]: param for param in create["parameters"]}
	assert params["Idempotency-Key"]["in"] == "header"
	assert "per-write idempotency key" in params["Idempotency-Key"]["description"]
	assert params[csrf_header_name]["in"] == "header"
	assert "Double-submit CSRF token" in params[csrf_header_name]["description"]
	assert "PrincipalExtractor" in create["description"]
	assert "TenantResolver" in create["description"]

	components = schema["components"]["schemas"]
	list_defs_schema = components["ListDefsResponse"]
	def_summary_schema = components["DefSummary"]
	create_schema = components["CreateInstanceRequest"]
	fire_schema = components["FireEventRequest"]
	assert list_defs_schema["properties"]["defs"]["items"]["$ref"].endswith(
		"/DefSummary"
	)
	assert def_summary_schema["properties"]["states"]["items"]["type"] == "string"
	assert create_schema["examples"][0]["def_key"] == "demo_claim"
	assert fire_schema["examples"][0]["event"] == "submit"


async def test_state_change_publishes_to_hub(client: httpx.AsyncClient, app: FastAPI) -> None:
	"""A successful event publishes a state-change envelope to the hub.

	E-41 / FA-04: ``mount_routers`` now wires a per-app hub on
	``app.state.flowforge_events_hub`` and overrides the
	``get_events_hub`` dependency, so subscribers must use the
	app-scoped hub to receive published envelopes.
	"""

	hub = app.state.flowforge_events_hub
	queue = await hub.subscribe()

	create = await client.post(
		f"{PREFIX}/instances",
		json={"def_key": "demo_claim"},
		headers=_idem("hub-create"),
	)
	instance_id = create.json()["id"]

	# Drain the create envelope first.
	first = await asyncio.wait_for(queue.get(), timeout=1.0)
	assert first["type"] == "instance.created"

	await client.post(
		f"{PREFIX}/instances/{instance_id}/events",
		json={"event": "submit"},
		headers=_idem("hub-submit"),
	)
	envelope: dict[str, Any] = await asyncio.wait_for(queue.get(), timeout=1.0)
	assert envelope["type"] == "instance.state_changed"
	assert envelope["from_state"] == "intake"
	assert envelope["to_state"] == "review"
	assert envelope["transition_id"] == "submit"

	await hub.unsubscribe(queue)


async def test_cookie_principal_extractor_round_trip() -> None:
	"""``CookiePrincipalExtractor`` issues + verifies a session cookie."""

	from flowforge_fastapi import CookiePrincipalExtractor

	extractor = CookiePrincipalExtractor(secret="s3cret")
	cookie_value = extractor.issue(
		Principal(user_id="carol", roles=("manager",), is_system=False)
	)

	# Reuse the request shape directly — no need for an app here.
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [
			(b"cookie", f"flowforge_session={cookie_value}".encode()),
		],
	}
	from starlette.requests import Request as StarletteRequest

	req = StarletteRequest(scope=scope)
	principal = await extractor(req)
	assert principal.user_id == "carol"
	assert "manager" in principal.roles

	# Tamper -> 401
	bad_scope = dict(scope)
	bad_scope["headers"] = [(b"cookie", b"flowforge_session=bogus.bogus")]
	bad_req = StarletteRequest(scope=bad_scope)
	with pytest.raises(HTTPException) as info:
		await extractor(bad_req)
	assert info.value.status_code == 401


async def test_cookie_principal_extractor_rejects_invalid_signature() -> None:
	secret = b"s3cret"
	payload = json.dumps(
		{"user_id": "carol", "roles": [], "is_system": False},
		sort_keys=True,
		separators=(",", ":"),
	).encode()
	body = urlsafe_b64encode(payload).rstrip(b"=")
	sig = urlsafe_b64encode(hmac.new(b"wrong", body, sha256).digest()).rstrip(b"=")
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [(b"cookie", b"flowforge_session=" + body + b"." + sig)],
	}
	extractor = CookiePrincipalExtractor(secret=secret)
	with pytest.raises(HTTPException) as info:
		await extractor(Request(scope=scope))
	assert info.value.detail == "invalid session signature"


async def test_cookie_principal_extractor_rejects_missing_and_expired() -> None:
	extractor = CookiePrincipalExtractor(secret="s3cret", ttl_seconds=1)
	scope: dict[str, Any] = {"type": "http", "method": "GET", "headers": []}
	with pytest.raises(HTTPException, match="401"):
		await extractor(Request(scope=scope))

	extractor._now = lambda: 1000.0
	cookie_value = extractor.issue(Principal(user_id="carol", roles=()))
	extractor._now = lambda: 1001.0
	expired_scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [(b"cookie", f"flowforge_session={cookie_value}".encode())],
	}
	with pytest.raises(HTTPException) as info:
		await extractor(Request(scope=expired_scope))
	assert info.value.detail == "session cookie expired"


async def test_cookie_principal_extractor_rejects_malformed_json_payload() -> None:
	secret = b"s3cret"
	body = urlsafe_b64encode(b"not-json").rstrip(b"=")
	sig = urlsafe_b64encode(hmac.new(secret, body, sha256).digest()).rstrip(b"=")
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [(b"cookie", b"flowforge_session=" + body + b"." + sig)],
	}
	extractor = CookiePrincipalExtractor(secret=secret)
	with pytest.raises(HTTPException) as info:
		await extractor(Request(scope=scope))
	assert info.value.detail == "malformed session payload"


async def test_cookie_principal_extractor_accepts_legacy_payload_without_exp() -> None:
	secret = b"s3cret"
	payload = json.dumps(
		{"user_id": "legacy", "roles": ["staff"], "is_system": False},
		sort_keys=True,
		separators=(",", ":"),
	).encode()
	body = urlsafe_b64encode(payload).rstrip(b"=")
	sig = urlsafe_b64encode(hmac.new(secret, body, sha256).digest()).rstrip(b"=")
	scope: dict[str, Any] = {
		"type": "http",
		"method": "GET",
		"headers": [(b"cookie", b"flowforge_session=" + body + b"." + sig)],
	}
	extractor = CookiePrincipalExtractor(secret=secret)
	principal = await extractor(Request(scope=scope))
	assert principal.user_id == "legacy"


async def test_registry_helpers_cover_missing_meta_and_reset(
	claim_workflow_def: WorkflowDef,
) -> None:
	registry = WorkflowDefRegistry()
	registry.register(claim_workflow_def)
	with pytest.raises(KeyError):
		registry.get("demo_claim", "missing")

	store = InstanceStore()
	instance = new_instance(claim_workflow_def)
	await store.create_instance(instance, workflow_def=claim_workflow_def, tenant_id="t-1")
	assert store.snapshots is not None
	assert await store.get(instance.id) is not None
	assert store.def_for(instance.id) == ("demo_claim", "1.0.0")
	assert store.def_for("missing") is None
	store.clear()
	assert await store.get(instance.id) is None


async def test_fire_with_unit_of_work_supports_transactional_and_rollback(
	claim_workflow_def: WorkflowDef,
) -> None:
	instance = new_instance(claim_workflow_def)
	principal = Principal(user_id="alice", roles=("staff",))
	calls: list[str] = []

	class TransactionalStore:
		async def fire_and_commit(self, **kwargs: Any) -> Any:
			calls.append(kwargs["event"])
			from flowforge.engine import fire

			return await fire(
				kwargs["wd"],
				kwargs["instance"],
				kwargs["event"],
				payload=kwargs["payload"],
				principal=kwargs["principal"],
				tenant_id=kwargs["tenant_id"],
			)

	transactional_store = TransactionalStore()
	assert isinstance(transactional_store, RuntimeUnitOfWork)
	result = await _fire_with_unit_of_work(
		wd=claim_workflow_def,
		instance=instance,
		event="submit",
		payload=None,
		principal=principal,
		tenant_id="t-1",
		idempotency_key="test-key",
		store=transactional_store,
	)
	assert result.new_state == "review"
	assert calls == ["submit"]

	class FailingStore:
		async def put(self, _instance: Any) -> None:
			raise RuntimeError("store down")

	with pytest.raises(RuntimeError, match="store down"):
		await _fire_with_unit_of_work(
			wd=claim_workflow_def,
			instance=instance,
			event="approve",
			payload=None,
			principal=principal,
			tenant_id="t-1",
		idempotency_key="test-key",
			store=FailingStore(),
		)
	assert instance.state == "review"

	class CasStore:
		def __init__(self) -> None:
			self.expected_seq: int | None = None

		async def compare_and_put(
			self,
			_instance: Any,
			*,
			expected_seq: int,
		) -> None:
			self.expected_seq = expected_seq

	cas_store = CasStore()
	assert isinstance(cas_store, OptimisticSnapshotStore)
	result = await _fire_with_unit_of_work(
		wd=claim_workflow_def,
		instance=instance,
		event="approve",
		payload=None,
		principal=principal,
		tenant_id="t-1",
		idempotency_key="test-key",
		store=cas_store,
	)
	assert result.new_state == "approved"
	assert cas_store.expected_seq == 1
