"""A blocked fire records why it did not apply, as an audit event."""

from __future__ import annotations

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import fire, new_instance


def _wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "review", "kind": "manual_review"},
		],
		"transitions": [
			{"id": "submit", "event": "submit", "from_state": "draft", "to_state": "review"},
		],
	})


async def test_a_blocked_fire_records_a_blocked_audit_event_with_its_reason() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "approve", tenant_id="t1")
	assert result.blocked is not None
	(audit,) = [a for a in result.audit_events if a.kind == "wf.claim.blocked"]
	assert audit.tenant_id == "t1"
	assert audit.subject_id == inst.id
	assert audit.payload["event"] == "approve"
	assert audit.payload["state"] == "draft"
	assert audit.payload["reason"] == "no_matching_transition"
	assert audit.payload["available_events"] == ["submit"]


async def test_an_applied_fire_records_no_blocked_event() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "submit", tenant_id="t1")
	assert [a for a in result.audit_events if a.kind == "wf.claim.blocked"] == []
