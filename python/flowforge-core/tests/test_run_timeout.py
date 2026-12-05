"""Workflow execution.timeout_seconds bounds a fire before any side effect is written."""

from __future__ import annotations

import importlib

import pytest

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import FireTimeoutError, fire, new_instance

# flowforge.engine re-exports a `fire` function, so fetch the module explicitly.
fire_module = importlib.import_module("flowforge.engine.fire")


class _SteppingClock:
	"""Each reading advances the clock by *step* seconds."""

	def __init__(self, step: float) -> None:
		self.now = 0.0
		self.step = step

	def monotonic(self) -> float:
		value = self.now
		self.now += self.step
		return value


def _wd(execution: dict | None) -> WorkflowDef:
	raw: dict = {
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "finish", "event": "finish", "from_state": "draft", "to_state": "done",
			 "effects": [{"kind": "notify", "template": "t"}]},
		],
	}
	if execution is not None:
		raw["execution"] = execution
	return WorkflowDef.model_validate(raw)


@pytest.fixture(autouse=True)
def _fakes() -> None:
	ff.reset_to_fakes()


async def test_a_fire_without_a_timeout_is_not_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(fire_module, "time", _SteppingClock(step=1000.0))
	wd = _wd(None)
	result = await fire(wd, new_instance(wd), "finish", tenant_id="t1")
	assert result.new_state == "done"


async def test_a_fire_inside_its_timeout_applies(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(fire_module, "time", _SteppingClock(step=1.0))
	wd = _wd({"timeout_seconds": 5})
	result = await fire(wd, new_instance(wd), "finish", tenant_id="t1")
	assert result.new_state == "done"


async def test_a_fire_past_its_timeout_fails_with_no_side_effect(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(fire_module, "time", _SteppingClock(step=3.0))
	wd = _wd({"timeout_seconds": 2})
	inst = new_instance(wd)
	seq_before = inst.seq
	events_before = list(ff.current().audit.events) if hasattr(ff.current().audit, "events") else []

	with pytest.raises(FireTimeoutError, match="timeout_seconds=2"):
		await fire(wd, inst, "finish", tenant_id="t1")

	assert inst.state == "draft"
	assert inst.seq == seq_before
	assert ff.current().audit.events == events_before
	assert ff.current().outbox.dispatched == []
