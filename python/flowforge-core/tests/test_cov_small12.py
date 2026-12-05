from datetime import datetime, timezone
from flowforge.dsl import WorkflowDef
from flowforge.engine.replay import replay_from_events, replay_summary
from flowforge.ports.types import AuditEvent

def _wd():
	return WorkflowDef.model_validate({
		"key":"s","version":"1","subject_kind":"s","initial_state":"a",
		"states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
		"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
	})

def test_replay_from_events_paths():
	wd=_wd()
	events=[
		AuditEvent(subject_kind="wf", subject_id="i", tenant_id="t", actor_user_id="u", kind="wf.s.transitioned", payload={"from_state":"a","to_state":"b","event":"go","actor_id":"u"}, occurred_at=datetime(2026,1,1,tzinfo=timezone.utc)),
		AuditEvent(subject_kind="wf", subject_id="i", tenant_id="t", actor_user_id="u", kind="wf.other.note", payload={}, occurred_at=datetime(2026,1,1,tzinfo=timezone.utc)),
		AuditEvent(subject_kind="wf", subject_id="i", tenant_id="t", actor_user_id="u", kind="wf.s.transitioned", payload={"from_state":"a","to_state":"b","event":"go"}, occurred_at=datetime(2026,1,2,tzinfo=timezone.utc)),
	]
	r=replay_from_events(wd, events, instance_id="i")
	assert r.instance_id == "i"
	assert r.final_state == "b"
	assert 1 in r.state_at
	assert r.state_after_step(1) == "b"
	s = replay_summary(r)
	assert "Consistent" in s

def test_replay_bad_payload():
	wd=_wd()
	events=[
		AuditEvent(subject_kind="wf", subject_id="i", tenant_id="t", actor_user_id="u", kind="wf.s.transitioned", payload={"event":"go"}, occurred_at=datetime(2026,1,1,tzinfo=timezone.utc)),
	]
	r=replay_from_events(wd, events, instance_id="i")
	assert r.is_consistent is False
	assert any("missing" in e for e in r.errors)
