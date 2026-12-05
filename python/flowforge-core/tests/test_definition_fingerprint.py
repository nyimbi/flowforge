"""Definition fingerprints: stable for identical definitions, changed by any edit."""

from __future__ import annotations

import copy

from flowforge.dsl import WorkflowDef
from flowforge.dsl.fingerprint import definition_fingerprint


def _wd(**overrides) -> WorkflowDef:
	raw = {
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "submit", "event": "submit", "from_state": "draft", "to_state": "done"},
		],
	}
	raw.update(overrides)
	return WorkflowDef.model_validate(raw)


def test_fingerprint_has_a_sha256_prefix_and_is_stable() -> None:
	first = definition_fingerprint(_wd())
	assert first.startswith("sha256:")
	assert len(first) == len("sha256:") + 64
	assert definition_fingerprint(_wd()) == first


def test_fingerprint_survives_a_round_trip_through_json() -> None:
	wd = _wd()
	round_tripped = WorkflowDef.model_validate(wd.model_dump(mode="json"))
	assert definition_fingerprint(round_tripped) == definition_fingerprint(wd)


def test_any_edit_changes_the_fingerprint() -> None:
	base = definition_fingerprint(_wd())
	edited = copy.deepcopy(_wd().model_dump(mode="json"))
	edited["transitions"][0]["to_state"] = "draft"
	assert definition_fingerprint(WorkflowDef.model_validate(edited)) != base


def test_a_version_bump_changes_the_fingerprint() -> None:
	assert definition_fingerprint(_wd(version="1.0.1")) != definition_fingerprint(_wd())
