from __future__ import annotations

import json
from pathlib import Path

from flowforge.replay.simulator import replay_ai_call

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "cross_runtime" / "fixtures" / "ai_replay_cases.json"


def test_replay_ai_cases():
    cases = json.loads(FIXTURE.read_text())
    for case in cases:
        out = replay_ai_call(case["recorded_ai"], case["state"])
        assert out["kind"] == case["expected_kind"]


def test_replay_ai_byte_identical():
    recorded = {"review": {"output": {"score": 1}}}
    a = json.dumps(replay_ai_call(recorded, "review"), sort_keys=True)
    b = json.dumps(replay_ai_call(recorded, "review"), sort_keys=True)
    assert a == b


def test_replay_ai_missing_state():
    from flowforge.replay.simulator import replay_ai_call
    assert replay_ai_call({"other": {"output": 1}}, "review")["kind"] == "ai_failed"
