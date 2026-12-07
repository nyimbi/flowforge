"""U06: effect-level retry is carried on outbox envelopes."""

from __future__ import annotations

import pytest

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,extra", [
    ("notify", {"template": "t"}),
    ("emit_signal", {"signal": "go"}),
    ("http_call", {"url": "https://example.test", "template": "t"}),
    ("fork_items", {"expr": {"var": "context.items"}}),
])
async def test_effect_retry_envelope_body(kind, extra):
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "execution": {"max_attempts": 5, "backoff_seconds": 10},
        "states": [{"name": "a", "kind": "automatic"},
                   {"name": "b", "kind": "terminal_success"}],
        "transitions": [{
            "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
            "effects": [{
                "kind": kind, **extra,
                "retry": {"max_attempts": 2, "backoff_seconds": 1},
            }],
        }],
    })
    instance = new_instance(wd)
    if kind == "fork_items":
        instance.context["items"] = ["a", "b"]
    result = await fire(wd, instance, "go", tenant_id="t1")
    envelopes = [e for e in result.outbox_envelopes if e.kind != "wf.state_changed"]
    assert envelopes
    for envelope in envelopes:
        assert envelope.body["effect_retry"]["max_attempts"] == 2
        assert envelope.body["execution"]["max_attempts"] == 2
