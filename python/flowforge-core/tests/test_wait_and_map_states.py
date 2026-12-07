"""parallel_map, timer, signal_wait, and subworkflow state kinds.

parallel_map fans out one token per item; each token advances through the
existing token_id path into a parallel_join. timer, signal_wait, and
subworkflow are wait states: the engine blocks events that do not satisfy
the wait and records what the host must do next.
"""

from datetime import datetime, timedelta, timezone

import pytest

from flowforge import config as ff
from flowforge.compiler import validate
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine._fork import RegionStillForkedError
from flowforge.engine.timers import TimerScheduler, TimerCandidate

pytestmark = pytest.mark.asyncio


def _map_wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "fanout",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "fan", "kind": "parallel_map", "fork_items_expr": "items"},
			{"name": "work", "kind": "manual_review"},
			{"name": "gather", "kind": "parallel_join"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "fan"},
			{"id": "branch", "event": "map_item", "from_state": "fan", "to_state": "work"},
			{"id": "item_done", "event": "item_done", "from_state": "work", "to_state": "gather"},
			{"id": "finish", "event": "finish", "from_state": "gather", "to_state": "done"},
		],
	})


def _map_instance(items):
	wd = _map_wd()
	inst = new_instance(wd, initial_context={"items": items})
	return wd, inst


# ---------------------------------------------------------------- parallel_map


async def test_map_entry_creates_one_token_per_item(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance(["x", "y", "z"])
	res = await fire(wd, inst, "go", tenant_id="t")
	assert inst.state == "fan"
	tokens = inst.tokens.list()
	assert len(tokens) == 3
	assert {t.state for t in tokens} == {"work"}
	assert {t.region for t in tokens} == {"fan"}
	assert sorted(t.context["index"] for t in tokens) == [0, 1, 2]
	assert {t.context["item"] for t in tokens} == {"x", "y", "z"}
	assert all(t.context["total"] == 3 for t in tokens)
	assert res.blocked is None


async def test_map_primary_fire_blocked_while_items_outstanding(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance(["x"])
	await fire(wd, inst, "go", tenant_id="t")
	with pytest.raises(RegionStillForkedError):
		await fire(wd, inst, "finish", tenant_id="t")


async def test_map_each_token_advances_and_last_one_collapses_to_join(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance(["x", "y"])
	await fire(wd, inst, "go", tenant_id="t")
	first, second = inst.tokens.list()

	await fire(wd, inst, "item_done", tenant_id="t", token_id=first.id)
	assert inst.state == "fan"
	assert len(inst.tokens.list()) == 1

	res = await fire(wd, inst, "item_done", tenant_id="t", token_id=second.id)
	assert inst.tokens.list() == []
	assert inst.state == "done"
	assert res.terminal is True


async def test_map_empty_list_completes_through_join(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance([])
	res = await fire(wd, inst, "go", tenant_id="t")
	assert inst.tokens.list() == []
	assert inst.state == "done"
	assert res.terminal is True


async def test_map_non_list_items_fail_and_leave_state_unchanged(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance("not-a-list")
	with pytest.raises(ValueError):
		await fire(wd, inst, "go", tenant_id="t")
	assert inst.state == "a"
	assert inst.tokens.list() == []


async def test_map_item_visible_to_token_guard(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd = WorkflowDef.model_validate({
		"key": "guarded",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "fan", "kind": "parallel_map", "fork_items_expr": "items"},
			{"name": "work", "kind": "manual_review"},
			{"name": "gather", "kind": "parallel_join"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "fan"},
			{"id": "branch", "event": "map_item", "from_state": "fan", "to_state": "work"},
			{"id": "big", "event": "check", "from_state": "work", "to_state": "gather",
			 "guards": [{"kind": "expr", "expr": {"==": [{"var": "token.item"}, "b"]}}],
			 "priority": 1},
			{"id": "other", "event": "check", "from_state": "work", "to_state": "work"},
			{"id": "finish", "event": "finish", "from_state": "gather", "to_state": "done"},
		],
	})
	inst = new_instance(wd, initial_context={"items": ["a", "b"]})
	await fire(wd, inst, "go", tenant_id="t")
	tok_a = next(t for t in inst.tokens.list() if t.context["item"] == "a")
	tok_b = next(t for t in inst.tokens.list() if t.context["item"] == "b")

	res_a = await fire(wd, inst, "check", tenant_id="t", token_id=tok_a.id)
	assert res_a.matched_transition_id == "other"
	res_b = await fire(wd, inst, "check", tenant_id="t", token_id=tok_b.id)
	assert res_b.matched_transition_id == "big"


async def test_map_refused_when_forks_disabled(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "0")
	wd, inst = _map_instance(["x"])
	with pytest.raises(ValueError, match="FLOWFORGE_FORKS_ENABLED"):
		await fire(wd, inst, "go", tenant_id="t")
	assert inst.state == "a"


def test_map_validator_requires_single_branch_and_items_expr():
	raw = _map_wd().model_dump(mode="json", exclude_none=True)
	raw["states"][1].pop("fork_items_expr")
	errors = validate(raw).errors
	assert any("fork_items_expr" in e for e in errors)

	raw = _map_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"].append(
		{"id": "branch2", "event": "map_item2", "from_state": "fan", "to_state": "work"}
	)
	errors = validate(raw).errors
	assert any("exactly one outgoing" in e for e in errors)


def test_map_validator_branch_must_lead_to_join():
	raw = _map_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"][2]["to_state"] = "done"
	errors = validate(raw).errors
	assert any("parallel_join" in e for e in errors)


def test_map_validator_branch_template_has_no_effects():
	raw = _map_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"][1]["effects"] = [{"kind": "audit", "template": "x"}]
	errors = validate(raw).errors
	assert any("must not declare guards, gates or effects" in e for e in errors)


# ---------------------------------------------------------------- timer


def _timer_wd(seconds: int = 60) -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "waiter",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "cool", "kind": "timer", "timer_seconds": seconds},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "cool"},
			{"id": "elapsed", "event": "timer_elapsed", "from_state": "cool", "to_state": "done"},
		],
	})


async def test_timer_entry_records_deadline():
	ff.reset_to_fakes()
	wd = _timer_wd(120)
	inst = new_instance(wd)
	before = datetime.now(timezone.utc)
	await fire(wd, inst, "go", tenant_id="t")
	rec = inst.context["__timer__"]
	assert rec["state"] == "cool"
	fire_at = datetime.fromisoformat(rec["fire_at"])
	assert before + timedelta(seconds=119) <= fire_at <= datetime.now(timezone.utc) + timedelta(seconds=121)


async def test_timer_blocks_events_until_due():
	ff.reset_to_fakes()
	wd = _timer_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	res = await fire(wd, inst, "timer_elapsed", tenant_id="t")
	assert res.blocked is not None
	assert res.blocked.reason == "timer_pending"
	assert inst.state == "cool"


async def test_timer_fires_once_due():
	ff.reset_to_fakes()
	wd = _timer_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	inst.context["__timer__"]["fire_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
	res = await fire(wd, inst, "timer_elapsed", tenant_id="t")
	assert res.blocked is None
	assert inst.state == "done"


async def test_timer_scheduler_fires_only_due_instances():
	ff.reset_to_fakes()
	wd = _timer_wd()
	due = new_instance(wd)
	later = new_instance(wd)
	await fire(wd, due, "go", tenant_id="t")
	await fire(wd, later, "go", tenant_id="t")
	due.context["__timer__"]["fire_at"] = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()

	results = await TimerScheduler().check_timers(
		[TimerCandidate(wd=wd, instance=due), TimerCandidate(wd=wd, instance=later)],
		tenant_id="t",
	)
	assert [r.instance_id for r in results] == [due.id]
	assert due.state == "done"
	assert later.state == "cool"


def test_timer_validator_requires_seconds_and_event():
	raw = _timer_wd().model_dump(mode="json", exclude_none=True)
	raw["states"][1].pop("timer_seconds")
	assert any("timer_seconds" in e for e in validate(raw).errors)

	raw = _timer_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"][1]["event"] = "later"
	assert any("timer_elapsed" in e for e in validate(raw).errors)


# ---------------------------------------------------------------- signal_wait


def _signal_wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "approval",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "wait", "kind": "signal_wait", "signal_name": "approved"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "wait"},
			{"id": "ok", "event": "approved", "from_state": "wait", "to_state": "done"},
		],
	})


async def test_signal_wait_blocks_other_events():
	ff.reset_to_fakes()
	wd = _signal_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	res = await fire(wd, inst, "something_else", tenant_id="t")
	assert res.blocked is not None
	assert res.blocked.reason == "awaiting_signal"
	assert res.blocked.available_events == ["approved"]
	assert inst.state == "wait"


async def test_signal_advances_wait_and_carries_payload():
	ff.reset_to_fakes()
	wd = _signal_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	res = await fire(wd, inst, "approved", tenant_id="t", payload={"by": "ops"})
	assert res.blocked is None
	assert inst.state == "done"


def test_signal_validator_requires_name_and_matching_events():
	raw = _signal_wd().model_dump(mode="json", exclude_none=True)
	raw["states"][1].pop("signal_name")
	assert any("signal_name" in e for e in validate(raw).errors)

	raw = _signal_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"][1]["event"] = "rejected"
	assert any("signal_name" in e for e in validate(raw).errors)


# ---------------------------------------------------------------- subworkflow


def _sub_wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "parent",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "call", "kind": "subworkflow", "subworkflow_key": "child_flow"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "call"},
			{"id": "returned", "event": "subworkflow_complete", "from_state": "call", "to_state": "done"},
		],
	})


async def test_subworkflow_entry_requests_child_start():
	ff.reset_to_fakes()
	wd = _sub_wd()
	inst = new_instance(wd)
	res = await fire(wd, inst, "go", tenant_id="t")
	starts = [e for e in res.outbox_envelopes if e.kind == "wf.subworkflow.start"]
	assert len(starts) == 1
	assert starts[0].body["subworkflow_key"] == "child_flow"
	assert starts[0].body["parent_instance_id"] == inst.id
	assert starts[0].body["return_state"] == "call"
	assert inst.context["__subworkflow__"] == {"key": "child_flow", "state": "call", "status": "running"}


async def test_subworkflow_blocks_events_while_child_runs():
	ff.reset_to_fakes()
	wd = _sub_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	res = await fire(wd, inst, "anything", tenant_id="t")
	assert res.blocked is not None
	assert res.blocked.reason == "awaiting_subworkflow"
	assert inst.state == "call"


async def test_subworkflow_complete_resumes_parent():
	ff.reset_to_fakes()
	wd = _sub_wd()
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	res = await fire(
		wd, inst, "subworkflow_complete", tenant_id="t",
		payload={"child_instance_id": "c1", "output": {"ok": True}},
	)
	assert res.blocked is None
	assert inst.state == "done"
	assert inst.context["__subworkflow__"]["status"] == "complete"


def test_subworkflow_validator_requires_key_and_completion_event():
	raw = _sub_wd().model_dump(mode="json", exclude_none=True)
	raw["states"][1].pop("subworkflow_key")
	assert any("subworkflow_key" in e for e in validate(raw).errors)

	raw = _sub_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"][1]["event"] = "finished"
	assert any("subworkflow_complete" in e for e in validate(raw).errors)


# ---------------------------------------------------------------- validator coverage


@pytest.mark.parametrize("build", [_map_wd, _timer_wd, _signal_wd, _sub_wd])
def test_valid_definitions_of_each_kind_pass_validation(build):
	assert validate(build().model_dump(mode="json", exclude_none=True)).errors == []


def test_hibernate_state_is_now_supported():
	raw = _timer_wd().model_dump(mode="json", exclude_none=True)
	raw["states"][1]["kind"] = "hibernate"
	raw["states"][1].pop("timer_seconds", None)
	raw["states"][1]["hibernate_seconds"] = 60
	raw["transitions"] = [
		{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"},
		{"id": "t2", "from_state": "b", "to_state": "b", "event": "wake"},
	]
	errors = validate(raw).errors
	assert not any("declared but not implemented" in e for e in errors)


@pytest.mark.parametrize(
	"build, state_name",
	[(_timer_wd, "cool"), (_signal_wd, "wait"), (_sub_wd, "call")],
)
def test_wait_state_without_outgoing_transition_is_rejected(build, state_name):
	raw = build().model_dump(mode="json", exclude_none=True)
	raw["transitions"] = [t for t in raw["transitions"] if t["from_state"] != state_name]
	errors = validate(raw).errors
	assert any(f"{state_name!r} has no outgoing transitions" in e for e in errors)


def test_parallel_join_without_outgoing_transition_is_rejected():
	raw = _map_wd().model_dump(mode="json", exclude_none=True)
	raw["transitions"] = [t for t in raw["transitions"] if t["from_state"] != "gather"]
	errors = validate(raw).errors
	assert any("must have an outgoing transition" in e for e in errors)


# ---------------------------------------------------------------- engine edge cases


async def test_map_items_path_missing_completes_like_empty_list(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd = _map_wd()
	inst = new_instance(wd, initial_context={})
	res = await fire(wd, inst, "go", tenant_id="t")
	assert inst.tokens.list() == []
	assert inst.state == "done"
	assert res.terminal is True


async def test_empty_map_runs_effects_on_join_exit(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd = WorkflowDef.model_validate({
		"key": "empty_effects",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "fan", "kind": "parallel_map", "fork_items_expr": "items"},
			{"name": "work", "kind": "manual_review"},
			{"name": "gather", "kind": "parallel_join"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "fan"},
			{"id": "branch", "event": "map_item", "from_state": "fan", "to_state": "work"},
			{"id": "item_done", "event": "item_done", "from_state": "work", "to_state": "gather"},
			{
				"id": "finish",
				"event": "finish",
				"from_state": "gather",
				"to_state": "done",
				"effects": [{"kind": "audit", "template": "map.finished"}],
			},
		],
	})
	inst = new_instance(wd, initial_context={"items": []})
	res = await fire(wd, inst, "go", tenant_id="t")
	assert inst.state == "done"
	assert any(evt.kind == "map.finished" for evt in res.audit_events)


def test_timer_due_is_false_without_a_timer_record():
	from flowforge.engine.timers import timer_due

	inst = new_instance(_timer_wd())
	inst.state = "cool"
	assert timer_due(inst) is False


async def test_timer_scheduler_records_failed_fire_without_raising():
	ff.reset_to_fakes()
	wd = WorkflowDef.model_validate({
		"key": "broken_timer",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "cool", "kind": "timer", "timer_seconds": 60},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "cool"},
			{
				"id": "elapsed",
				"event": "timer_elapsed",
				"from_state": "cool",
				"to_state": "done",
				# An unknown operator fails at evaluation time in strict mode.
				"effects": [{"kind": "set", "target": "x", "expr": {"no_such_op": [1]}}],
			},
		],
	})
	inst = new_instance(wd)
	await fire(wd, inst, "go", tenant_id="t")
	inst.context["__timer__"]["fire_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()

	results = await TimerScheduler().check_timers([TimerCandidate(wd=wd, instance=inst)], tenant_id="t")
	assert len(results) == 1
	assert results[0].fired is False
	assert results[0].error
	assert inst.state == "cool"


async def test_map_results_aggregate_in_index_order_whatever_the_completion_order(monkeypatch):
	ff.reset_to_fakes()
	monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED", "1")
	wd, inst = _map_instance(["x", "y", "z"])
	await fire(wd, inst, "go", tenant_id="t")
	by_index = {t.context["index"]: t for t in inst.tokens.list()}

	for index in (2, 0, 1):
		await fire(
			wd, inst, "item_done", tenant_id="t",
			payload={"value": f"r{index}"}, token_id=by_index[index].id,
		)

	assert inst.state == "done"
	aggregate = inst.context["__map__"]["fan"]
	assert aggregate["results"] == [{"value": "r0"}, {"value": "r1"}, {"value": "r2"}]
	assert aggregate["status"] == "completed"
	assert aggregate["completed"] == aggregate["total"] == 3
