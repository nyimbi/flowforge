from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowforge.dsl import WorkflowDef
from flowforge.ports.types import Principal
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state, get_registry
from flowforge import config as ff


def test_next_events_endpoint():
	reset_state(); ff.reset_to_fakes()
	wd=WorkflowDef.model_validate({'key':'explain','version':'1.0.0','subject_kind':'thing','initial_state':'draft','states':[{'name':'draft','kind':'manual_review'},{'name':'done','kind':'terminal_success'}],'transitions':[{'id':'t1','from_state':'draft','to_state':'done','event':'submit'}]})
	get_registry().register(wd)
	app=FastAPI()
	mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id='u1')), tenant_resolver=StaticTenantResolver('t1'), allow_inmemory_idempotency=True)
	c=TestClient(app)
	r=c.post('/instances', json={'def_key':'explain'}, headers={'Idempotency-Key':'k1'})
	assert r.status_code == 201
	iid=r.json()['id']
	r2=c.get(f'/instances/{iid}/next')
	assert r2.status_code == 200
	body=r2.json()
	assert body['available_events'] == ['submit']
	assert body['transitions'][0]['event'] == 'submit'
