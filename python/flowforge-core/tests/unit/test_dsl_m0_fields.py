from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff


def test_new_fields_default_to_current_behaviour() -> None:
	wd = WorkflowDef.model_validate(
		{
			"key": "t",
			"version": "1",
			"subject_kind": "s",
			"initial_state": "a",
			"states": [{"name": "a", "kind": "manual_review"}, {"name": "b", "kind": "terminal_success"}],
			"transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
		}
	)
	assert wd.triggers == []
	assert wd.states[0].subworkflow_input == {}
	assert wd.states[0].subworkflow_close == "request_cancel"
	assert wd.states[0].sla is None
	assert wd.escalations == []


def test_escalation_action_kind_is_closed() -> None:
	from flowforge.dsl.workflow_def import EscalationAction

	with pytest.raises(ValidationError):
		EscalationAction(kind="raise_priority")


@pytest.mark.asyncio
async def test_ai_call_is_rejected_until_m7() -> None:
	ff.reset_to_fakes()
	wd = WorkflowDef.model_validate(
		{
			"key": "t",
			"version": "1",
			"subject_kind": "s",
			"initial_state": "a",
			"states": [{"name": "a", "kind": "manual_review"}, {"name": "b", "kind": "terminal_success"}],
			"transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go", "effects": [{"kind": "ai_call"}]}],
		}
	)
	inst = new_instance(wd)
	with pytest.raises(NotImplementedError, match="ai_call requires M7"):
		await fire(wd, inst, "go", tenant_id="t1")
