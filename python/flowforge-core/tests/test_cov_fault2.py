import pytest
from flowforge.replay.fault import FaultInjector, FaultSpec, FaultMode

def test_fault_injector_asserts_and_active():
    with pytest.raises(AssertionError):
        FaultInjector("nope")  # type: ignore[arg-type]
    inj = FaultInjector([])
    with pytest.raises(AssertionError):
        inj.register("nope")  # type: ignore[arg-type]
    with pytest.raises(AssertionError):
        inj.apply_to_context([], FaultSpec(mode=FaultMode.gate_fail))  # type: ignore[arg-type]
    with pytest.raises(AssertionError):
        inj.apply_to_context({}, "nope")  # type: ignore[arg-type]
    spec = FaultSpec(mode=FaultMode.gate_fail, target_state="a", target_event="go")
    inj.register(spec)
    assert inj._active_specs("a", "go") == [spec]
    assert inj._active_specs("a", "other") == []
