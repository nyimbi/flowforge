import pytest
from datetime import datetime, timezone, timedelta
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.engine.hibernate import WakeScheduler
from flowforge.engine.sla_scheduler import check_sla_breaches, SlaCandidate, is_sla_breached

pytestmark = pytest.mark.asyncio

def _wd():
	return WorkflowDef.model_validate({
		"key":"s","version":"1","subject_kind":"s","initial_state":"a",
		"states":[{"name":"a","kind":"manual_review","sla":{"breach_seconds":10},"hibernate_seconds":5},{"name":"b","kind":"terminal_success"}],
		"transitions":[{"id":"wake","from_state":"a","to_state":"b","event":"wake"},{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
	})

async def test_wake_scheduler_exception_path(monkeypatch):
	wd=_wd(); inst=new_instance(wd)
	inst.context["__hibernate__"] = {"entered_at": datetime(2026,1,1,tzinfo=timezone.utc).isoformat(), "wake_at": datetime(2026,1,1,tzinfo=timezone.utc).isoformat(), "seconds":0}
	from flowforge.engine import hibernate as hmod
	async def boom(*a, **k):
		raise RuntimeError("boom")
	monkeypatch.setattr("flowforge.engine.request.fire", boom)
	class Cand:
		pass
	c = Cand()
	c.instance = inst
	c.wd = wd
	c.state_entered_at = datetime(2026,1,1,tzinfo=timezone.utc)
	s = WakeScheduler()
	res = await s.check_hibernations([c], now=datetime(2026,1,2,tzinfo=timezone.utc))
	assert len(res)==1
	assert res[0].fired is False
	assert "boom" in (res[0].error or "")

async def test_sla_exception_path(monkeypatch):
	wd=_wd(); inst=new_instance(wd)
	now=datetime(2026,1,1,tzinfo=timezone.utc)
	cand=SlaCandidate(instance=inst, wd=wd, state_entered_at=now)
	from flowforge.engine import sla_scheduler as smod
	async def boom(*a, **k):
		raise RuntimeError("boom")
	monkeypatch.setattr("flowforge.engine.request.fire", boom)
	res = await check_sla_breaches([cand], now=now+timedelta(seconds=20), tenant_id="t1")
	assert res[0].fired is False
	assert "boom" in (res[0].error or "")

def test_sla_zero_breach():
	wd=WorkflowDef.model_validate({"key":"s","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review","sla":{"breach_seconds":0}},{"name":"b","kind":"terminal_success"}],"transitions":[]})
	inst=new_instance(wd)
	ok,_=is_sla_breached(SlaCandidate(instance=inst, wd=wd, state_entered_at=datetime(2026,1,1,tzinfo=timezone.utc)), now=datetime(2026,1,2,tzinfo=timezone.utc))
	assert ok is False
