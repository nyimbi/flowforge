import pytest
from flowforge.dsl import WorkflowDef

pytestmark = pytest.mark.asyncio

def test_execution_policy_parses():
    wd = WorkflowDef.model_validate({
        "key":"p","version":"1","subject_kind":"s","initial_state":"a",
        "execution":{"max_attempts":5,"backoff_seconds":10,"timeout_seconds":30,"delay_seconds":2},
        "states":[{"name":"a","kind":"terminal_success"}],
        "transitions":[],
    })
    assert wd.execution is not None
    assert wd.execution.max_attempts == 5
    assert wd.execution.delay_seconds == 2
