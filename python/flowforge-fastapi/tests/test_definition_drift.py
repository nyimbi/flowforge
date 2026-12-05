"""Startup drift check: deployed definitions must match their pinned fingerprints."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from flowforge.dsl import WorkflowDef
from flowforge.dsl.fingerprint import definition_fingerprint
from flowforge.ports.types import Principal

from flowforge import config as ff
from flowforge_fastapi import (
	ConfigError,
	StaticPrincipalExtractor,
	StaticTenantResolver,
	get_registry,
	mount_routers,
	reset_state,
)


def _wd(to_state: str = "done") -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "submit", "event": "submit", "from_state": "draft", "to_state": to_state},
		],
	})


def _mount(pins: dict[str, str] | None) -> None:
	mount_routers(
		FastAPI(),
		principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
		tenant_resolver=StaticTenantResolver("t1"),
		allow_inmemory_idempotency=True,
		expected_fingerprints=pins,
	)


@pytest.fixture(autouse=True)
def _clean_state():
	reset_state()
	ff.reset_to_fakes()
	yield
	reset_state()


def test_a_deployed_definition_matching_its_pin_starts() -> None:
	wd = _wd()
	get_registry().register(wd)
	_mount({"claim@1.0.0": definition_fingerprint(wd)})


def test_an_edited_definition_is_reported_as_drift() -> None:
	get_registry().register(_wd(to_state="done"))
	pinned_before_edit = definition_fingerprint(_wd(to_state="review"))
	with pytest.raises(ConfigError, match="claim@1.0.0.*drift"):
		_mount({"claim@1.0.0": pinned_before_edit})


def test_a_deployed_definition_without_a_pin_is_rejected() -> None:
	get_registry().register(_wd())
	with pytest.raises(ConfigError, match="claim@1.0.0.*not pinned"):
		_mount({})


def test_a_pin_without_a_deployed_definition_is_rejected() -> None:
	get_registry().register(_wd())
	pins = {"claim@1.0.0": definition_fingerprint(_wd()), "ghost@9.9.9": "sha256:00"}
	with pytest.raises(ConfigError, match="ghost@9.9.9.*not deployed"):
		_mount(pins)
