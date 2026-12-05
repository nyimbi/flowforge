"""Hub request authentication branches and the unsigned-install metric.

Routes are exercised through FastAPI's TestClient against a real registry
signed with the in-repo HMAC dev signer. Faults are port-level: a metrics sink
that raises, and an extractor that raises a deliberate HTTP rejection.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from fastapi import HTTPException
from fastapi.testclient import TestClient
from flowforge_jtbd.registry.manifest import JtbdManifest, bundle_hash
from flowforge_jtbd.registry.signing import sign_manifest
from flowforge_signing_kms import HmacDevSigning

from flowforge import config as ff
from flowforge.testing.port_fakes import InMemoryMetrics
from flowforge_jtbd_hub.app import create_app
from flowforge_jtbd_hub.registry import PackageRegistry
from flowforge_jtbd_hub.rbac import Principal, Role
from flowforge_jtbd_hub.trust import TrustConfig


class _BrokenMetrics:
	def emit(self, name: str, value: float, labels: Any = None) -> None:
		raise RuntimeError("metrics backend unavailable")


def _signing() -> HmacDevSigning:
	return HmacDevSigning(secret="auth-test-secret", key_id="auth-test-key")


def _bundle(name: str) -> bytes:
	return f'{{"project":{{"name":"{name}","package":"{name}","domain":"insurance"}}}}'.encode()


def _manifest(name: str = "flowforge-jtbd-auth-test") -> JtbdManifest:
	return JtbdManifest(
		name=name,
		version="1.0.0",
		description="auth path fixture",
		author="flowforge",
		tags=["auth"],
		bundle_hash=bundle_hash(_bundle(name)),
	)


def _published_registry(*, signed: bool) -> tuple[PackageRegistry, str]:
	registry = PackageRegistry(signing=_signing())
	manifest = _manifest()
	bundle = _bundle(manifest.name)

	async def _publish() -> None:
		if signed:
			await registry.publish(await sign_manifest(manifest, _signing()), bundle)
		else:
			await registry.publish(manifest, bundle, allow_unsigned=True)

	asyncio.run(_publish())
	return registry, manifest.name


def _demote(client: TestClient, name: str, **headers: str):
	return client.post(
		f"/api/jtbd-hub/packages/{name}/1.0.0/demote",
		json={"reason": "auth path test"},
		headers=headers,
	)


def _sync_admin(request: Any) -> Principal | None:
	if request is not None and request.headers.get("Authorization") == "Bearer sync-admin":
		return Principal(user_id="sync", roles=(Role.HUB_ADMIN,))
	return None


def _rejecting(request: Any) -> Principal | None:
	raise HTTPException(status_code=403, detail="account suspended")


# ---------------------------------------------------------------- principal resolution


def test_synchronous_extractor_result_is_used_directly() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, principal_extractor=_sync_admin))
	assert _demote(client, name, Authorization="Bearer sync-admin").status_code == 200


def test_deliberate_extractor_rejection_reaches_the_client_unchanged() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, principal_extractor=_rejecting))
	response = _demote(client, name, Authorization="Bearer anything")
	assert response.status_code == 403
	assert response.json()["detail"] == "account suspended"


def test_legacy_admin_token_is_accepted_and_counted() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, admin_token="legacy-token"))
	metrics = InMemoryMetrics()
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		response = _demote(client, name, Authorization="Bearer legacy-token")
	assert response.status_code == 200, response.text
	assert [n for n, _, _ in metrics.points] == ["flowforge_jtbd_hub_admin_legacy_token_uses_total"]


def test_legacy_admin_token_still_works_when_the_metric_sink_fails() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, admin_token="legacy-token"))
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
		response = _demote(client, name, Authorization="Bearer legacy-token")
	assert response.status_code == 200, response.text


def test_wrong_legacy_token_is_anonymous() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, admin_token="legacy-token"))
	assert _demote(client, name, Authorization="Bearer not-the-token").status_code in (401, 403)


# ---------------------------------------------------------------- unsigned install metric


def test_unsigned_install_emits_the_unsigned_metric() -> None:
	registry, name = _published_registry(signed=False)
	metrics = InMemoryMetrics()
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		result = asyncio.run(
			registry.install(name, "1.0.0", trust=TrustConfig(), accept_unsigned=True)
		)
	assert result.verified_signature is False
	assert [n for n, _, _ in metrics.points] == ["flowforge_jtbd_hub_package_install_unsigned_total"]


def test_unsigned_install_is_not_blocked_by_a_failing_metric_sink() -> None:
	registry, name = _published_registry(signed=False)
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
		result = asyncio.run(
			registry.install(name, "1.0.0", trust=TrustConfig(), accept_unsigned=True)
		)
	assert result.verified_signature is False


def _async_admin(request: Any):
	async def _resolve() -> Principal | None:
		if request is not None and request.headers.get("Authorization") == "Bearer async-admin":
			return Principal(user_id="async", roles=(Role.HUB_ADMIN,))
		return None

	return _resolve()


def test_asynchronous_extractor_result_is_awaited() -> None:
	registry, name = _published_registry(signed=True)
	client = TestClient(create_app(registry, principal_extractor=_async_admin))
	assert _demote(client, name, Authorization="Bearer async-admin").status_code == 200
