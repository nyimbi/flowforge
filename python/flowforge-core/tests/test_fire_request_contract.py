"""The FireRequest contract: every entry point supplies an idempotency key.

A request whose key was already applied to the instance is a no-op. The
engine remembers the most recent keys in the instance context, so a replayed
timer, signal, or HTTP call cannot advance the workflow twice.
"""

from __future__ import annotations

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import new_instance
from flowforge.engine.request import IDEMPOTENCY_RETENTION, FireRequest, fire_request


def _tick_wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "ticker",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "tick", "event": "tick", "from_state": "a", "to_state": "a"},
			{"id": "finish", "event": "finish", "from_state": "a", "to_state": "done"},
		],
	})


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize(
	"kwargs",
	[
		{"event": "", "tenant_id": "t1", "idempotency_key": "k"},
		{"event": "tick", "tenant_id": "", "idempotency_key": "k"},
		{"event": "tick", "tenant_id": "t1", "idempotency_key": "   "},
	],
)
def test_request_requires_an_event_a_tenant_and_a_key(kwargs: dict[str, str]) -> None:
	with pytest.raises(ValueError):
		FireRequest(**kwargs)


# ---------------------------------------------------------------- behaviour


async def test_a_new_key_applies_the_transition() -> None:
	wd = _tick_wd()
	inst = new_instance(wd)
	result = await fire_request(wd, inst, FireRequest(event="finish", tenant_id="t1", idempotency_key="k-1"))
	assert result.terminal is True
	assert inst.state == "done"
	assert result.duplicate is False


async def test_a_repeated_key_is_a_no_op() -> None:
	wd = _tick_wd()
	inst = new_instance(wd)
	req = FireRequest(event="tick", tenant_id="t1", idempotency_key="k-1")
	await fire_request(wd, inst, req)
	seq_after_first = inst.seq

	again = await fire_request(wd, inst, req)

	assert again.duplicate is True
	assert again.audit_events == []
	assert again.outbox_envelopes == []
	assert inst.seq == seq_after_first


async def test_a_different_key_on_the_same_event_applies_again() -> None:
	wd = _tick_wd()
	inst = new_instance(wd)
	await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="k-1"))
	seq_after_first = inst.seq
	second = await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="k-2"))
	assert second.duplicate is False
	assert inst.seq == seq_after_first + 1


async def test_keys_are_remembered_only_within_the_retention_window() -> None:
	wd = _tick_wd()
	inst = new_instance(wd)
	await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="oldest"))
	for n in range(IDEMPOTENCY_RETENTION):
		await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key=f"filler-{n}"))

	reapplied = await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="oldest"))

	assert reapplied.duplicate is False


async def test_a_recent_key_is_still_recognised_after_many_others() -> None:
	wd = _tick_wd()
	inst = new_instance(wd)
	await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="recent"))
	for n in range(IDEMPOTENCY_RETENTION - 1):
		await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key=f"filler-{n}"))

	again = await fire_request(wd, inst, FireRequest(event="tick", tenant_id="t1", idempotency_key="recent"))

	assert again.duplicate is True
