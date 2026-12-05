import os
import pytest
from fastapi import FastAPI
from flowforge.dsl import WorkflowDef
from flowforge.ports.types import Principal
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state, get_registry
from flowforge_fastapi import ConfigError
from flowforge import config as ff


def _wd():
	return WorkflowDef.model_validate({'key':'ok','version':'1.0.0','subject_kind':'thing','initial_state':'draft','states':[{'name':'draft','kind':'manual_review'},{'name':'done','kind':'terminal_success'}],'transitions':[{'id':'t1','from_state':'draft','to_state':'done','event':'submit'}]})


def test_mount_verify_on_startup_ok():
	reset_state(); ff.reset_to_fakes()
	get_registry().register(_wd())
	app=FastAPI()
	mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id='u1')), tenant_resolver=StaticTenantResolver('t1'), allow_inmemory_idempotency=True, verify_on_startup=True)
	assert app


def test_mount_verify_on_startup_bad_def():
	reset_state(); ff.reset_to_fakes()
	bad=_wd()
	bad.transitions[0].to_state = 'nope'  # type: ignore[misc]
	get_registry().register(bad)
	app=FastAPI()
	with pytest.raises(Exception):
		mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id='u1')), tenant_resolver=StaticTenantResolver('t1'), allow_inmemory_idempotency=True, verify_on_startup=True)


def test_mount_requires_durable_idempotency_in_prod_mode(monkeypatch):
	reset_state(); ff.reset_to_fakes()
	monkeypatch.setenv('FLOWFORGE_REQUIRE_DURABLE_STORES','1')
	app=FastAPI()
	with pytest.raises(ConfigError):
		mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id='u1')), tenant_resolver=StaticTenantResolver('t1'), allow_test_defaults=True)
	monkeypatch.delenv('FLOWFORGE_REQUIRE_DURABLE_STORES', raising=False)
