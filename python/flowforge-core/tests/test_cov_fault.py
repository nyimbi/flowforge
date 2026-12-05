import pytest
from flowforge.replay.fault import FaultInjector, FaultSpec, FaultMode

def test_fault_injector_basic():
    spec = FaultSpec(mode=FaultMode.gate_fail, target_state="a", target_event="go")
    inj = FaultInjector([spec])
    assert inj.should_inject("a") is spec
    assert inj.should_inject("b") is None
    inj2 = FaultInjector([])
    inj2.register(spec)
    assert inj2.should_inject("a") is spec

def test_fault_apply_to_context_modes():
    inj = FaultInjector([])
    ctx = {"x": 1}
    for mode in [FaultMode.sla_breach, FaultMode.doc_missing, FaultMode.delegation_expired, FaultMode.partner_404, FaultMode.webhook_5xx, FaultMode.gate_fail, FaultMode.lookup_oracle_bypass]:
        out = inj.apply_to_context(ctx, FaultSpec(mode=mode))
        assert out["__fault__"]["mode"] == mode.value
        assert out["x"] == 1
    # original not mutated
    assert "__fault__" not in ctx
