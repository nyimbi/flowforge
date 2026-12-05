import pytest
from flowforge.dsl.workflow_def import Gate
from flowforge.engine.gates import evaluate_gate, GateNotSatisfiedError, PermissionDeniedError, UnsupportedGateError

pytestmark = pytest.mark.asyncio

class _Rbac:
	def __init__(self, ok=True):
		self.ok=ok
	async def has_permission(self, principal, permission, scope):
		return self.ok

class _Docs:
	def __init__(self, docs):
		self.docs=docs
	async def list_for_subject(self, subject_id, kinds=None):
		return self.docs

class _Cfg:
	rbac=None
	documents=None

class _P:
	user_id='u'
	is_system=False


async def test_permission_missing_name():
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='permission', permission=None), defn=None, eval_ctx={}, config=_Cfg(), principal=_P(), tenant_id='t')

async def test_permission_no_principal():
	with pytest.raises(PermissionDeniedError):
		await evaluate_gate(Gate(kind='permission', permission='p'), defn=None, eval_ctx={}, config=_Cfg(), principal=None, tenant_id='t')

async def test_permission_system():
	await evaluate_gate(Gate(kind='permission', permission='p'), defn=None, eval_ctx={}, config=_Cfg(), principal=type('S',(),{'user_id':'s','is_system':True})(), tenant_id='t')

async def test_permission_no_rbac():
	with pytest.raises(PermissionDeniedError):
		await evaluate_gate(Gate(kind='permission', permission='p'), defn=None, eval_ctx={}, config=_Cfg(), principal=_P(), tenant_id='t')

async def test_permission_denied_and_allowed():
	cfg=_Cfg(); cfg.rbac=_Rbac(False)
	with pytest.raises(PermissionDeniedError):
		await evaluate_gate(Gate(kind='permission', permission='p'), defn=None, eval_ctx={}, config=cfg, principal=_P(), tenant_id='t')
	cfg.rbac=_Rbac(True)
	await evaluate_gate(Gate(kind='permission', permission='p'), defn=None, eval_ctx={}, config=cfg, principal=_P(), tenant_id='t')

async def test_expr_gate():
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='expr', expr=None), defn=None, eval_ctx={}, config=_Cfg(), principal=None, tenant_id='t')
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='expr', expr={'==':[1,2]}), defn=None, eval_ctx={}, config=_Cfg(), principal=None, tenant_id='t')
	await evaluate_gate(Gate(kind='expr', expr={'==':[1,1]}), defn=None, eval_ctx={}, config=_Cfg(), principal=None, tenant_id='t')

async def test_documents_complete_gate():
	cfg=_Cfg()
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='documents_complete', subject_kind='k'), defn=None, eval_ctx={}, config=cfg, principal=None, tenant_id='t', instance_id='i1')
	cfg.documents=_Docs([])
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='documents_complete', subject_kind='k'), defn=None, eval_ctx={}, config=cfg, principal=None, tenant_id='t', instance_id='i1')
	cfg.documents=_Docs([{'status':'ok','complete':False}])
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='documents_complete', subject_kind='k'), defn=None, eval_ctx={}, config=cfg, principal=None, tenant_id='t', instance_id='i1')
	cfg.documents=_Docs([{'status':'pending'}])
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='documents_complete', subject_kind='k'), defn=None, eval_ctx={}, config=cfg, principal=None, tenant_id='t', instance_id='i1')
	cfg.documents=_Docs([{'status':'complete'}])
	await evaluate_gate(Gate(kind='documents_complete', subject_kind='k'), defn=None, eval_ctx={}, config=cfg, principal=None, tenant_id='t', instance_id='i1')

async def test_unsupported_gate():
	# unsupported kinds fail closed
	with pytest.raises(Exception):
		await evaluate_gate(Gate(kind='custom_webhook'), defn=None, eval_ctx={}, config=_Cfg(), principal=None, tenant_id='t')

async def test_approval_gate():
	cfg=_Cfg()
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='approval', tier=1), defn=None, eval_ctx={'context':{}}, config=cfg, principal=None, tenant_id='t')
	await evaluate_gate(Gate(kind='approval', tier=1), defn=None, eval_ctx={'context':{'__approvals__':{'1':True}}}, config=cfg, principal=None, tenant_id='t')
	await evaluate_gate(Gate(kind='approval', ref='r1'), defn=None, eval_ctx={'context':{'__approvals__':{'r1':True}}}, config=cfg, principal=None, tenant_id='t')

async def test_checklist_gate():
	cfg=_Cfg()
	with pytest.raises(GateNotSatisfiedError):
		await evaluate_gate(Gate(kind='checklist_complete', ref='k1'), defn=None, eval_ctx={'context':{}}, config=cfg, principal=None, tenant_id='t')
	await evaluate_gate(Gate(kind='checklist_complete', ref='k1'), defn=None, eval_ctx={'context':{'__checklists__':{'k1':True}}}, config=cfg, principal=None, tenant_id='t')

async def test_documents_complete_template_ref():
	cfg=_Cfg(); cfg.documents=_Docs([{'status':'complete'}])
	await evaluate_gate(Gate(kind='documents_complete', subject_kind='k', subject_id='{{context.id}}'), defn=None, eval_ctx={'context':{'id':'abc'}}, config=cfg, principal=None, tenant_id='t', instance_id='i1')

async def test_documents_complete_template_ref_missing_path():
	cfg=_Cfg(); cfg.documents=_Docs([{'status':'complete'}])
	# unresolved ref falls back to instance_id, so it passes
	await evaluate_gate(Gate(kind='documents_complete', subject_kind='k', subject_id='{{context.missing.foo}}'), defn=None, eval_ctx={'context':{'missing': 1}}, config=cfg, principal=None, tenant_id='t', instance_id='i1')
