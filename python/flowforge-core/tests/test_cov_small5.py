from datetime import datetime, timezone, timedelta
import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.engine.hibernate import begin_hibernate, is_due_for_wake, compact_history
from flowforge.engine.sla_scheduler import is_sla_breached, check_sla_breaches, SlaCandidate
from flowforge.engine.replay import replay_summary, ReplayResult, ReplayStep
from flowforge.expr.evaluator import evaluate
from flowforge.dmn import evaluate_dmn, DmnTable


def _wd_sla():
	return WorkflowDef.model_validate({
		"key": "s", "version": "1", "subject_kind": "s", "initial_state": "a",
		"states": [{"name": "a", "kind": "manual_review", "sla": {"breach_seconds": 10}}, {"name": "b", "kind": "terminal_success"}],
		"transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
	})


def _wd():
	return WorkflowDef.model_validate({
		"key": "s", "version": "1", "subject_kind": "s", "initial_state": "a",
		"states": [{"name": "a", "kind": "manual_review"}, {"name": "b", "kind": "terminal_success"}],
		"transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
	})


def test_hibernate_compact_and_due():
	wd = _wd()
	inst = new_instance(wd)
	state_def = type("S", (), {"name": "a", "hibernate_seconds": 5})()
	now = datetime(2026, 1, 1, tzinfo=timezone.utc)
	begin_hibernate(inst, state_def, now=now)
	assert is_due_for_wake(inst, now=now + timedelta(seconds=6)) is True
	assert is_due_for_wake(inst, now=now + timedelta(seconds=1)) is False
	inst.context["__hibernate__"] = {"entered_at": now.isoformat(), "wake_at": None, "seconds": None}
	assert is_due_for_wake(inst, now=now) is False
	inst.history = [f"h{i}" for i in range(120)]
	removed = compact_history(inst, keep=5)
	assert removed == 115
	assert inst.history[0].startswith("[compacted")
	assert len(inst.history) == 6


async def test_sla_scheduler_paths():
	wd = _wd_sla()
	inst = new_instance(wd)
	now = datetime(2026, 1, 1, tzinfo=timezone.utc)
	cand = SlaCandidate(instance=inst, wd=wd, state_entered_at=now)
	ok, elapsed = is_sla_breached(cand, now=now + timedelta(seconds=20))
	assert ok is True and elapsed >= 20
	wd2 = _wd()
	inst2 = new_instance(wd2)
	ok2, _ = is_sla_breached(SlaCandidate(instance=inst2, wd=wd2, state_entered_at=now), now=now)
	assert ok2 is False
	res = await check_sla_breaches([cand], now=now + timedelta(seconds=20), tenant_id="t1")
	assert len(res) == 1 and res[0].fired is True
	bad = WorkflowDef.model_validate({"key": "s", "version": "1", "subject_kind": "s", "initial_state": "a", "states": [{"name": "a", "kind": "manual_review"}], "transitions": []})
	instb = new_instance(bad)
	ok3, _ = is_sla_breached(SlaCandidate(instance=instb, wd=bad, state_entered_at=now), now=now)
	assert ok3 is False


def test_expr_unknown_strict_and_ops():
	with pytest.raises(Exception):
		evaluate({"nope": [1]}, {}, strict_ops=True)
	assert evaluate({"is_null": [None]}, {}) is True
	assert evaluate({"concat": ["a", None, "b"]}, {}) == "ab"


def test_dmn_any_collect_unknown():
	t = DmnTable.model_validate({"id": "t", "hit_policy": "ANY", "rules": [
		{"id": "r1", "conditions": [{"field": "x", "op": "eq", "value": 1}], "outputs": {"y": 1}},
		{"id": "r2", "conditions": [{"field": "x", "op": "eq", "value": 1}], "outputs": {"y": 2}},
	]})
	with pytest.raises(Exception):
		evaluate_dmn(t, {"x": 1})
	t2 = DmnTable.model_validate({"id": "t2", "hit_policy": "COLLECT", "rules": [
		{"id": "r1", "conditions": [{"field": "x", "op": "eq", "value": 1}], "outputs": {"y": 1}},
	]})
	assert evaluate_dmn(t2, {"x": 1}) == [{"y": 1}]
	t3 = DmnTable.model_validate({"id": "t3", "hit_policy": "FIRST", "rules": [
		{"id": "r1", "conditions": [{"field": "s", "op": "starts_with", "value": "he"}], "outputs": {"ok": True}},
	]})
	out = evaluate_dmn(t3, {"s": "hello"})
	assert out == {"ok": True} or out == [{"ok": True}]


def test_replay_summary_and_errors():
	step = ReplayStep(seq=1, event="go", from_state="a", to_state="b", timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), actor_id="u")
	r = ReplayResult(instance_id="i", def_key="k", initial_state="a", final_state="b", steps=[step], is_consistent=True, errors=[])
	s = replay_summary(r)
	assert "i" in s and "go" in s
	r2 = ReplayResult(instance_id="i", def_key="k", initial_state="a", final_state="a", steps=[], is_consistent=False, errors=["boom"])
	s2 = replay_summary(r2)
	assert "boom" in s2
