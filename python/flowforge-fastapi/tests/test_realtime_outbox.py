"""Realtime state changes delivered from the outbox envelope the engine writes.

The envelope comes from a real fire through a timer-style path, which the
HTTP route never sees. The handler must publish it to the hub with the same
message shape the HTTP route publishes, so subscribers need only one parser.
"""

from __future__ import annotations

import asyncio

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import fire, new_instance
from flowforge.ports.types import OutboxEnvelope
from flowforge_fastapi.realtime import state_change_handler
from flowforge_fastapi.ws import WorkflowEventsHub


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


async def test_a_state_change_envelope_is_published_to_subscribers() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "submit", tenant_id="t1", principal=None)
	(envelope,) = [e for e in result.outbox_envelopes if e.kind == "wf.state_changed"]

	hub = WorkflowEventsHub()
	queue = await hub.subscribe()
	await state_change_handler(hub)(envelope)
	message = await asyncio.wait_for(queue.get(), timeout=1.0)

	assert message["type"] == "instance.state_changed"
	assert message["instance_id"] == inst.id
	assert message["from_state"] == "draft"
	assert message["to_state"] == "review"
	assert message["transition_id"] == "submit"
	assert message["seq"] == inst.seq
	assert message["tenant_id"] == "t1"
	assert message["terminal"] is False


async def test_the_handler_ignores_envelopes_of_other_kinds() -> None:
	hub = WorkflowEventsHub()
	queue = await hub.subscribe()
	await state_change_handler(hub)(OutboxEnvelope(kind="wf.notify", tenant_id="t1", body={}))
	assert queue.empty()
