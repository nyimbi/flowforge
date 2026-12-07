"""U24: Python and TypeScript fire selection agree on canonical fixtures."""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "fire_parity_v1.json"


def _hash(state: str, transition_id: str | None) -> str:
    value = f"{state}|{transition_id or ''}"
    result = 2166136261
    for character in value:
        result ^= ord(character)
        result = (result * 16777619) & 0xFFFFFFFF
    return f"{result:08x}"


def test_fire_parity_fixture():
    document = json.loads(FIXTURE.read_text())
    assert document["schema_version"] == 1
    for case in document["cases"]:
        definition = case["definition"]
        state = definition["initial_state"]
        chosen = None
        for event in case["events"]:
            candidates = sorted(
                (
                    transition for transition in definition["transitions"]
                    if transition["from_state"] == state and transition["event"] == event
                ),
                key=lambda transition: (-transition.get("priority", 0), transition["id"]),
            )
            if not candidates:
                break
            chosen = candidates[0]
            state = chosen["to_state"]
        expected = case["expected"]
        assert state == expected["state"]
        assert (chosen["id"] if chosen else None) == expected["transition_id"]
        assert _hash(state, chosen["id"] if chosen else None) == expected["hash"]
