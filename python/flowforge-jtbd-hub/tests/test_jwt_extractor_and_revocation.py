"""JWT principal extraction and in-process revocation.

Tokens are issued and verified through the real extractor with the in-repo
InMemorySigning port. The only doubles are port faults: a signer whose verify
raises, and a metrics sink that fails. Both replace a dependency that cannot
fail on demand, and each is named for what it injects.
"""

from __future__ import annotations

import base64
import dataclasses
import json
from typing import Any

import pytest

from flowforge import config as ff
from flowforge.testing.port_fakes import InMemoryMetrics, InMemorySigning
from flowforge_jtbd_hub.jwt_extractor import JwtPrincipalExtractor, make_jwt_extractor
from flowforge_jtbd_hub.rbac import Role
from flowforge_jtbd_hub.token_revocation import RevocationList


def _b64(data: bytes) -> str:
	return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _headers(token: str) -> Any:
	return SimpleRequest({"Authorization": f"Bearer {token}"})


class SimpleRequest:
	def __init__(self, headers: dict[str, str]) -> None:
		self.headers = headers


def _payload_of(token: str) -> dict[str, Any]:
	raw = token.split(".", 1)[1]
	return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


class _RaisingVerifySigning(InMemorySigning):
	"""Port fault: verify() raises the given exception."""

	def __init__(self, exc: Exception) -> None:
		super().__init__()
		self._exc = exc

	async def verify(self, payload: bytes, signature: bytes, key_id: str) -> bool:
		raise self._exc


class _AsyncRevocation:
	"""A durable-style revocation backend whose lookups are awaitable."""

	def __init__(self, revoked: set[tuple[str, str]]) -> None:
		self._revoked = revoked

	async def is_revoked(self, user_id: str, jti: str) -> bool:
		return (user_id, jti) in self._revoked


class _BrokenMetrics:
	def record_histogram(self, name: str, value: float, labels: Any = None) -> None:
		raise RuntimeError("metrics backend unavailable")


@pytest.fixture()
def extractor() -> JwtPrincipalExtractor:
	return JwtPrincipalExtractor(InMemorySigning("hub-key"), revocation=RevocationList())


# ---------------------------------------------------------------- issuance and extraction


async def test_issued_token_extracts_its_principal(extractor: JwtPrincipalExtractor) -> None:
	token = await extractor.aissue_token("alice", [Role.HUB_ADMIN.value])
	principal = await extractor(_headers(token))
	assert principal is not None
	assert principal.user_id == "alice"
	assert principal.roles == (Role.HUB_ADMIN,)


async def test_sync_alias_returns_a_coroutine_that_issues_a_token(extractor: JwtPrincipalExtractor) -> None:
	token = await extractor.issue_token("bob", [Role.AUDITOR.value], exp_seconds=60)
	assert _payload_of(token)["user_id"] == "bob"


async def test_unknown_roles_are_dropped_and_known_ones_kept(extractor: JwtPrincipalExtractor) -> None:
	token = await extractor.aissue_token("carol", ["auditor", "from_the_future"])
	principal = await extractor(_headers(token))
	assert principal is not None
	assert principal.roles == (Role.AUDITOR,)


async def test_lowercase_authorization_header_is_accepted(extractor: JwtPrincipalExtractor) -> None:
	token = await extractor.aissue_token("dana", [])
	principal = await extractor(SimpleRequest({"authorization": f"Bearer {token}"}))
	assert principal is not None and principal.user_id == "dana"


async def test_issuance_emits_a_metric_when_a_metrics_port_is_configured(extractor: JwtPrincipalExtractor) -> None:
	metrics = InMemoryMetrics()
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		await extractor.aissue_token("erin", [])
	assert [name for name, _, _ in metrics.points] == ["flowforge_jwt_tokens_issued_total"]


async def test_issuance_survives_a_broken_metrics_port(extractor: JwtPrincipalExtractor) -> None:
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
		token = await extractor.aissue_token("frank", [])
	assert _payload_of(token)["user_id"] == "frank"


# ---------------------------------------------------------------- rejection paths


@pytest.mark.parametrize(
	"headers",
	[
		{},
		{"Authorization": ""},
		{"Authorization": "Basic dXNlcjpwYXNz"},
	],
)
async def test_absent_or_non_bearer_credentials_yield_no_principal(extractor, headers: dict[str, str]) -> None:
	assert await extractor(SimpleRequest(headers)) is None


async def test_request_without_a_headers_attribute_yields_no_principal(extractor) -> None:
	assert await extractor(object()) is None


async def test_token_without_a_signature_separator_is_rejected(extractor) -> None:
	assert await extractor(_headers("nodothere")) is None


async def test_token_with_undecodable_base64_is_rejected(extractor) -> None:
	assert await extractor(_headers("%%%.%%%")) is None


async def test_token_whose_payload_is_not_json_is_rejected(extractor) -> None:
	token = _b64(b"sig") + "." + _b64(b"not json at all")
	assert await extractor(_headers(token)) is None


async def test_payload_without_a_key_id_is_rejected(extractor) -> None:
	payload = json.dumps({"user_id": "x", "jti": "j", "exp": 9999999999}).encode()
	token = _b64(b"sig") + "." + _b64(payload)
	assert await extractor(_headers(token)) is None


async def test_tampered_payload_fails_signature_verification(extractor) -> None:
	token = await extractor.aissue_token("gina", [])
	sig, _ = token.split(".", 1)
	forged = dict(_payload_of(token), user_id="admin")
	tampered = sig + "." + _b64(json.dumps(forged, separators=(",", ":")).encode())
	assert await extractor(_headers(tampered)) is None


async def test_expired_token_is_rejected(extractor) -> None:
	token = await extractor.aissue_token("hank", [], exp_seconds=-5)
	assert await extractor(_headers(token)) is None


async def test_token_without_user_id_or_jti_is_rejected(extractor) -> None:
	for missing in ("user_id", "jti"):
		claims = {"user_id": "ivy", "jti": "j1", "exp": 9999999999, "key_id": "hub-key", "roles": []}
		claims.pop(missing)
		payload = json.dumps(claims, separators=(",", ":")).encode()
		signature = await InMemorySigning("hub-key").sign_payload(payload)
		token = _b64(signature) + "." + _b64(payload)
		assert await extractor(_headers(token)) is None, missing


async def test_revoked_token_is_rejected_after_revocation(extractor) -> None:
	token = await extractor.aissue_token("jo", [])
	claims = _payload_of(token)
	assert await extractor(_headers(token)) is not None

	extractor._revocation.revoke(claims["user_id"], claims["jti"], ttl_seconds=60)

	assert await extractor(_headers(token)) is None


async def test_awaitable_revocation_backends_are_honoured() -> None:
	signing = InMemorySigning("hub-key")
	extractor = JwtPrincipalExtractor(signing, revocation=_AsyncRevocation({("kim", "t-1")}))
	claims = {"user_id": "kim", "jti": "t-1", "exp": 9999999999, "key_id": "hub-key", "roles": []}
	payload = json.dumps(claims, separators=(",", ":")).encode()
	token = _b64(await signing.sign_payload(payload)) + "." + _b64(payload)
	assert await extractor(_headers(token)) is None


@pytest.mark.parametrize("fault", [ValueError("unknown key id"), KeyError("kid")])
async def test_key_lookup_failures_mean_an_invalid_token(fault: Exception) -> None:
	extractor = JwtPrincipalExtractor(_RaisingVerifySigning(fault), revocation=RevocationList())
	token = _b64(b"sig") + "." + _b64(json.dumps({"key_id": "gone", "user_id": "u", "jti": "j", "exp": 9999999999}).encode())
	assert await extractor(_headers(token)) is None


async def test_infrastructure_failures_propagate_so_callers_can_return_503() -> None:
	extractor = JwtPrincipalExtractor(
		_RaisingVerifySigning(ConnectionError("kms unreachable")),
		revocation=RevocationList(),
	)
	token = _b64(b"sig") + "." + _b64(json.dumps({"key_id": "hub-key", "user_id": "u", "jti": "j", "exp": 9999999999}).encode())
	with pytest.raises(ConnectionError, match="kms unreachable"):
		await extractor(_headers(token))


# ---------------------------------------------------------------- construction


def test_factory_builds_an_extractor_with_a_default_revocation_list() -> None:
	extractor = make_jwt_extractor(InMemorySigning("k"))
	assert isinstance(extractor, JwtPrincipalExtractor)
	assert isinstance(extractor._revocation, RevocationList)


def test_durable_requirement_without_a_database_fails_closed(monkeypatch) -> None:
	monkeypatch.setenv("FLOWFORGE_REQUIRE_DURABLE_STORES", "1")
	monkeypatch.delenv("FLOWFORGE_DATABASE_URL", raising=False)
	with pytest.raises(RuntimeError, match="process-local"):
		make_jwt_extractor(InMemorySigning("k"))


def test_durable_auto_wire_failure_falls_back_and_fails_closed(monkeypatch) -> None:
	monkeypatch.setenv("FLOWFORGE_REQUIRE_DURABLE_STORES", "1")
	monkeypatch.setenv("FLOWFORGE_DATABASE_URL", "notadialect://nowhere")
	with pytest.raises(RuntimeError, match="process-local"):
		make_jwt_extractor(InMemorySigning("k"))


def test_multiworker_flag_also_requires_a_durable_store(monkeypatch) -> None:
	monkeypatch.setenv("FLOWFORGE_MULTIWORKER", "1")
	monkeypatch.delenv("FLOWFORGE_REQUIRE_DURABLE_STORES", raising=False)
	monkeypatch.delenv("FLOWFORGE_DATABASE_URL", raising=False)
	with pytest.raises(RuntimeError):
		RevocationList()
	assert isinstance(RevocationList(allow_inmemory=True), RevocationList)


# ---------------------------------------------------------------- revocation list


def test_revoked_pair_is_reported_and_others_are_not() -> None:
	revocation = RevocationList()
	revocation.revoke("alice", "t-1", ttl_seconds=60)
	assert revocation.is_revoked("alice", "t-1") is True
	assert revocation.is_revoked("alice", "t-2") is False
	assert revocation.is_revoked("bob", "t-1") is False


def test_expired_entries_are_evicted_on_lookup() -> None:
	revocation = RevocationList()
	revocation.revoke("alice", "t-1", ttl_seconds=-1)
	assert revocation.is_revoked("alice", "t-1") is False
	assert len(revocation) == 0


def test_length_counts_only_live_entries() -> None:
	revocation = RevocationList()
	revocation.revoke("a", "1", ttl_seconds=60)
	revocation.revoke("b", "2", ttl_seconds=-1)
	assert len(revocation) == 1


def test_re_revoking_extends_the_expiry_clock() -> None:
	revocation = RevocationList()
	revocation.revoke("alice", "t-1", ttl_seconds=-1)
	revocation.revoke("alice", "t-1", ttl_seconds=60)
	assert revocation.is_revoked("alice", "t-1") is True


def test_first_rejection_records_propagation_lag_exactly_once() -> None:
	revocation = RevocationList()
	metrics = InMemoryMetrics()
	revocation.revoke("alice", "t-1", ttl_seconds=60)
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		assert revocation.is_revoked("alice", "t-1") is True
		assert revocation.is_revoked("alice", "t-1") is True
	assert [name for name, _, _ in metrics.histograms] == ["flowforge_jwt_revocation_propagation_seconds"]


def test_metrics_failure_during_rejection_does_not_change_the_answer() -> None:
	revocation = RevocationList()
	revocation.revoke("alice", "t-1", ttl_seconds=60)
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
		assert revocation.is_revoked("alice", "t-1") is True


async def test_segment_that_is_not_valid_base64_is_rejected(extractor) -> None:
	assert await extractor(_headers("a.b")) is None


def test_durable_store_is_selected_when_a_database_url_is_configured(monkeypatch) -> None:
	from flowforge_sqlalchemy.revocation_store import SqlAlchemyRevocationList

	monkeypatch.setenv("FLOWFORGE_REQUIRE_DURABLE_STORES", "1")
	monkeypatch.setenv("FLOWFORGE_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
	extractor = make_jwt_extractor(InMemorySigning("k"))
	assert isinstance(extractor._revocation, SqlAlchemyRevocationList)
