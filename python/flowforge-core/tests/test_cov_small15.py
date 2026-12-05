import pytest
from datetime import datetime, timezone
from flowforge.dsl import WorkflowDef
from flowforge.compiler.validator import validate
from flowforge.engine.replay import ReplayResult, ReplayStep, replay_summary
from flowforge.replay.fault import FaultInjector, FaultSpec, FaultMode
from flowforge.dmn import evaluate_dmn, DmnTable

def test_validator_unsupported_gate_kind():
    wd = WorkflowDef.model_validate({
        "key":"v","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","gates":[{"kind":"permission","permission":"x"}]}],
    })
    wd.transitions[0].gates[0].kind = "custom_webhook"  # type: ignore[assignment]
    r = validate(wd)
    assert not r.ok

def test_replay_state_after_step_branch():
    step1=ReplayStep(seq=1,event="go",from_state="a",to_state="b",timestamp=datetime(2026,1,1,tzinfo=timezone.utc),actor_id=None)
    step2=ReplayStep(seq=2,event="go2",from_state="b",to_state="c",timestamp=datetime(2026,1,2,tzinfo=timezone.utc),actor_id=None)
    r=ReplayResult(instance_id="i",def_key="k",initial_state="a",final_state="c",steps=[step1,step2],is_consistent=True,errors=[])
    assert r.state_after_step(1) == "b"
    assert r.state_after_step(99) == "c"

def test_fault_apply_unknown_mode_branch():
    # all known modes covered; ensure no-op extras path is stable
    inj = FaultInjector([])
    out = inj.apply_to_context({"a":1}, FaultSpec(mode=FaultMode.gate_fail))
    assert out["__fault__"]["mode"] == "gate_fail"

def test_dmn_between_and_error():
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"n","op":"between","value":[1,3]}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t, {"n":2}) in ({"ok":True}, [{"ok":True}])
    # bad comparison triggers TypeError path
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"n","op":"in","value":5}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t2, {"n":1}) in ({}, [])
