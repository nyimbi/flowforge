"""Edge cases for tenant resolution: header lookup, JWT verification, host parsing.

Each case is a request a real deployment can receive. Malformed input must
fail closed with TenantResolutionError, never fall through to a default tenant.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from flowforge import config as ff
from flowforge.testing.port_fakes import InMemoryMetrics
from flowforge_tenancy import (
	HeaderTenantResolver,
	JwtClaimTenantResolver,
	SubdomainTenantResolver,
	TenantResolutionError,
)
from flowforge_tenancy.single import _validate_guc_key

pytestmark = pytest.mark.asyncio


def _b64(data: bytes) -> str:
	return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _token(payload: dict[str, Any], *, secret: str = "s3cret", alg: str = "HS256") -> str:
	header = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
	body = _b64(json.dumps(payload).encode())
	digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
	sig = hmac.new(secret.encode(), f"{header}.{body}".encode(), digest).digest()
	return f"{header}.{body}.{_b64(sig)}"


class _Plain:
	"""A request-like object with neither a ``headers`` attribute nor a mapping shape."""


class _GetOnlyHeaders:
	"""A headers container exposing ``get`` but not the Mapping protocol."""

	def __init__(self, values: dict[str, str]) -> None:
		self._values = values

	def get(self, key: str) -> str | None:
		return self._values.get(key)


# ---------------------------------------------------------------- tenant id cleaning


async def test_non_string_jwt_tenant_claim_is_rejected():
	token = _token({"tenant_id": 42})
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="must be a string"):
		resolver()


async def test_jwt_request_without_authorization_header_is_rejected():
	resolver = JwtClaimTenantResolver(lambda: {}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="missing jwt header"):
		resolver()


async def test_blank_tenant_id_is_rejected():
	resolver = HeaderTenantResolver(lambda: {"X-Tenant-ID": "   "})
	with pytest.raises(TenantResolutionError, match="is empty"):
		resolver()


async def test_tenant_id_with_unsafe_characters_is_rejected():
	resolver = HeaderTenantResolver(lambda: {"X-Tenant-ID": "acme/../other"})
	with pytest.raises(TenantResolutionError, match="unsupported characters"):
		resolver()


# ---------------------------------------------------------------- header lookup


async def test_header_resolver_reads_request_without_headers_attribute_as_mapping():
	resolver = HeaderTenantResolver(lambda: {"x-tenant-id": "acme"})
	assert resolver() == "acme"


async def test_header_resolver_reports_missing_header_for_plain_objects():
	resolver = HeaderTenantResolver(lambda: _Plain())
	with pytest.raises(TenantResolutionError, match="missing tenant header"):
		resolver()


async def test_header_resolver_reads_get_only_headers_container():
	resolver = HeaderTenantResolver(lambda: SimpleNamespace(headers=_GetOnlyHeaders({"X-Tenant-ID": "beta"})))
	assert resolver() == "beta"


async def test_header_resolver_falls_back_to_default_when_absent():
	resolver = HeaderTenantResolver(lambda: {}, default="fallback")
	assert resolver() == "fallback"


async def test_header_resolver_rejects_unsafe_default():
	resolver = HeaderTenantResolver(lambda: {}, default="bad default!")
	with pytest.raises(TenantResolutionError, match="default"):
		resolver()


async def test_optional_header_without_default_reports_unconfigured():
	resolver = HeaderTenantResolver(lambda: {}, required=False)
	with pytest.raises(TenantResolutionError, match="not configured"):
		resolver()


async def test_header_lookup_matches_upper_case_spelling():
	resolver = HeaderTenantResolver(lambda: {"X-TENANT-ID": "gamma"})
	assert resolver() == "gamma"


async def test_header_lookup_matches_title_case_spelling():
	resolver = HeaderTenantResolver(lambda: {"X-Tenant-Id": "epsilon"})
	assert resolver() == "epsilon"


async def test_header_lookup_scans_mixed_case_keys_on_mapping():
	resolver = HeaderTenantResolver(lambda: {"Other": "x", "X-tenant-ID": "eta"})
	assert resolver() == "eta"


async def test_header_lookup_returns_missing_when_mapping_has_no_match():
	resolver = HeaderTenantResolver(lambda: {"Other": "x"})
	with pytest.raises(TenantResolutionError, match="missing tenant header"):
		resolver()


async def test_header_lookup_returns_missing_for_non_mapping_non_get_headers():
	resolver = HeaderTenantResolver(lambda: SimpleNamespace(headers=[("X-Tenant-ID", "zeta")]))
	with pytest.raises(TenantResolutionError, match="missing tenant header"):
		resolver()


# ---------------------------------------------------------------- bearer and JWT parsing


async def test_jwt_accepts_bare_token_without_bearer_prefix():
	resolver = JwtClaimTenantResolver(
		lambda: {"Authorization": _token({"tenant_id": "acme"})},
		secret="s3cret",
	)
	assert resolver() == "acme"


async def test_jwt_rejects_token_with_wrong_segment_count():
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": "Bearer a.b"}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="header, payload, and signature"):
		resolver()


async def test_jwt_rejects_non_ascii_segments():
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": "é.b.c"}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="invalid base64url"):
		resolver()


async def test_jwt_rejects_segment_that_is_not_json():
	not_json = _b64(b"{not json")
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": f"{not_json}.{not_json}.x"}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="is not valid JSON"):
		resolver()


async def test_jwt_rejects_segment_that_is_json_but_not_an_object():
	array_segment = _b64(b"[1, 2]")
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": f"{array_segment}.{array_segment}.x"}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="must be a JSON object"):
		resolver()


# ---------------------------------------------------------------- JWT signature policy


async def test_jwt_signature_check_requires_a_secret():
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": _token({"tenant_id": "acme"})})
	with pytest.raises(TenantResolutionError, match="requires a secret"):
		resolver()


async def test_jwt_rejects_algorithm_outside_allow_list():
	token = _token({"tenant_id": "acme"}, alg="HS512")
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret", algorithms=("HS256",))
	with pytest.raises(TenantResolutionError, match="is not allowed"):
		resolver()


async def test_jwt_rejects_none_algorithm_even_if_listed():
	token = _b64(json.dumps({"alg": "none"}).encode()) + "." + _b64(b'{"tenant_id":"acme"}') + ".x"
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret", algorithms=("none",))
	with pytest.raises(TenantResolutionError, match="is not allowed"):
		resolver()


async def test_jwt_accepts_sha384_and_sha512_when_allowed():
	for alg in ("HS384", "HS512"):
		resolver = JwtClaimTenantResolver(
			lambda alg=alg: {"Authorization": _token({"tenant_id": "acme"}, alg=alg)},
			secret="s3cret",
			algorithms=(alg,),
		)
		assert resolver() == "acme"


# ---------------------------------------------------------------- JWT time claims


async def test_jwt_rejects_expired_token():
	token = _token({"tenant_id": "acme", "exp": time.time() - 60})
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="expired"):
		resolver()


async def test_jwt_leeway_accepts_recently_expired_token():
	token = _token({"tenant_id": "acme", "exp": time.time() - 5})
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret", leeway_seconds=30)
	assert resolver() == "acme"


async def test_jwt_rejects_token_before_not_before():
	token = _token({"tenant_id": "acme", "nbf": time.time() + 600})
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret")
	with pytest.raises(TenantResolutionError, match="not yet valid"):
		resolver()


async def test_jwt_leeway_accepts_slightly_early_token():
	token = _token({"tenant_id": "acme", "nbf": time.time() + 5})
	resolver = JwtClaimTenantResolver(lambda: {"Authorization": token}, secret="s3cret", leeway_seconds=30)
	assert resolver() == "acme"


# ---------------------------------------------------------------- subdomain resolution


async def test_subdomain_reads_hostname_from_request_url():
	request = SimpleNamespace(url=SimpleNamespace(hostname="Acme.example.com."))
	resolver = SubdomainTenantResolver(lambda: request, base_domain="example.com")
	assert resolver() == "acme"


async def test_subdomain_requires_a_host_header_when_no_url():
	resolver = SubdomainTenantResolver(lambda: {})
	with pytest.raises(TenantResolutionError, match="missing host header"):
		resolver()


async def test_subdomain_rejects_host_header_without_hostname():
	resolver = SubdomainTenantResolver(lambda: {"Host": ":8080"})
	with pytest.raises(TenantResolutionError, match="does not contain a hostname"):
		resolver()


async def test_subdomain_without_base_domain_uses_first_label():
	resolver = SubdomainTenantResolver(lambda: {"Host": "delta.internal:8443"})
	assert resolver() == "delta"


async def test_subdomain_ignores_reserved_label_when_no_base_domain():
	resolver = SubdomainTenantResolver(lambda: {"Host": "www.example.com"})
	with pytest.raises(TenantResolutionError, match="ignored subdomain label"):
		resolver()


async def test_subdomain_rejects_host_outside_base_domain():
	resolver = SubdomainTenantResolver(lambda: {"Host": "acme.other.org"}, base_domain="example.com")
	with pytest.raises(TenantResolutionError, match="outside base domain"):
		resolver()


async def test_subdomain_rejects_nested_labels_under_base_domain():
	resolver = SubdomainTenantResolver(lambda: {"Host": "a.b.example.com"}, base_domain="example.com")
	with pytest.raises(TenantResolutionError, match="multiple subdomain labels"):
		resolver()


# ---------------------------------------------------------------- GUC key validation


async def test_invalid_guc_key_is_counted_and_rejected():
	metrics = InMemoryMetrics()
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		with pytest.raises(ValueError, match="invalid GUC key"):
			_validate_guc_key("bad key; drop")
	assert [name for name, _, _ in metrics.points] == ["flowforge_tenancy_invalid_guc_key_total"]


class _FailingMetrics:
	"""A metrics sink that always fails; validation must still raise its own error."""

	def emit(self, name: str, value: float, labels: Any = None) -> None:
		raise RuntimeError("metrics backend unavailable")


async def test_invalid_guc_key_still_raises_when_metrics_sink_fails():
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_FailingMetrics())):
		with pytest.raises(ValueError, match="invalid GUC key"):
			_validate_guc_key("bad key")
