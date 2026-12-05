"""ExecutionContext: a typed view of the fields every engine envelope carries.

Handlers read the same fields the engine wrote, so the accessor is checked
against envelopes produced by real fires, not hand-built dictionaries.
"""

from __future__ import annotations

import dataclasses

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.engine.envelope_context import ExecutionContext
from flowforge.engine.fire import fire, new_instance
from flowforge.ports.types import OutboxEnvelope


def _wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "claim_intake",
		"version": "2.1.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"execution": {"max_attempts": 4, "backoff_seconds": 9},
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [{
			"id": "submit", "event": "submit", "from_state": "draft", "to_state": "done",
			"effects": [{"kind": "notify", "template": "claim.submitted"}],
		}],
	})


async def test_context_reads_the_fields_a_real_notify_envelope_carries() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "submit", tenant_id="tenant-a", jtbd_id="claim_intake", jtbd_version="2.1.0")
	(envelope,) = [e for e in result.outbox_envelopes if e.kind == "wf.notify"]

	ctx = ExecutionContext.from_envelope(envelope)

	assert ctx.tenant_id == "tenant-a"
	assert ctx.instance_id == inst.id
	assert ctx.correlation_id == inst.id
	assert ctx.jtbd_id == "claim_intake"
	assert ctx.jtbd_version == "2.1.0"
	assert ctx.execution is not None
	assert ctx.execution["max_attempts"] == 4


def test_missing_optional_fields_are_none() -> None:
	env = OutboxEnvelope(kind="x", tenant_id="t", body={})
	ctx = ExecutionContext.from_envelope(env)
	assert ctx.instance_id is None
	assert ctx.jtbd_id is None
	assert ctx.execution is None


def test_context_is_immutable() -> None:
	ctx = ExecutionContext.from_envelope(OutboxEnvelope(kind="x", tenant_id="t", body={}))
	with pytest.raises(dataclasses.FrozenInstanceError):
		ctx.tenant_id = "other"  # type: ignore[misc]


def test_a_non_object_execution_block_is_rejected() -> None:
	env = OutboxEnvelope(kind="x", tenant_id="t", body={"execution": ["not", "a", "map"]})
	with pytest.raises(ValueError, match="execution"):
		ExecutionContext.from_envelope(env)
