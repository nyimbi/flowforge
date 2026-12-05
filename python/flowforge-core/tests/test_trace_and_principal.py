"""Trace and principal identity reach the state change and the audit trail."""

from __future__ import annotations

from flowforge.dsl import WorkflowDef
from flowforge.engine.envelope_context import ExecutionContext
from flowforge.engine.fire import fire, new_instance
from flowforge.engine.request import FireRequest, fire_request
from flowforge.ports.types import Principal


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


async def test_trace_id_is_carried_on_the_state_change_and_the_audit_event() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "submit", tenant_id="t1", trace_id="trace-abc")
	(state_change,) = [e for e in result.outbox_envelopes if e.kind == "wf.state_changed"]
	transitioned = next(a for a in result.audit_events if a.kind == "wf.claim.transitioned")
	assert state_change.body["trace_id"] == "trace-abc"
	assert transitioned.payload["trace_id"] == "trace-abc"


async def test_fire_request_passes_its_trace_id_through() -> None:
	wd = _wd()
	inst = new_instance(wd)
	req = FireRequest(event="submit", tenant_id="t1", idempotency_key="k1", trace_id="trace-xyz",
		principal=Principal(user_id="alice"))
	result = await fire_request(wd, inst, req)
	(state_change,) = [e for e in result.outbox_envelopes if e.kind == "wf.state_changed"]
	assert state_change.body["trace_id"] == "trace-xyz"
	assert state_change.body["actor_user_id"] == "alice"


async def test_execution_context_exposes_actor_and_trace() -> None:
	wd = _wd()
	inst = new_instance(wd)
	req = FireRequest(event="submit", tenant_id="t1", idempotency_key="k2", trace_id="trace-9",
		principal=Principal(user_id="bob"))
	result = await fire_request(wd, inst, req)
	(state_change,) = [e for e in result.outbox_envelopes if e.kind == "wf.state_changed"]
	ctx = ExecutionContext.from_envelope(state_change)
	assert ctx.actor_user_id == "bob"
	assert ctx.trace_id == "trace-9"


async def test_effect_envelopes_carry_the_actor_and_trace() -> None:
	wd = WorkflowDef.model_validate({
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [{
			"id": "finish", "event": "finish", "from_state": "draft", "to_state": "done",
			"effects": [{"kind": "notify", "template": "t"}],
		}],
	})
	inst = new_instance(wd)
	result = await fire(wd, inst, "finish", tenant_id="t1", trace_id="trace-e",
		principal=Principal(user_id="carol"))
	(notify,) = [e for e in result.outbox_envelopes if e.kind == "wf.notify"]
	assert notify.body["actor_user_id"] == "carol"
	assert notify.body["trace_id"] == "trace-e"
