"""U30: canonical portable event log export, validation and import."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from flowforge.replay.event_log import (
    CANONICAL_VERSION,
    EventLogError,
    canonical_json,
    export_event_log,
    import_event_log,
    validate_event_log,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _events():
    return [
        {"seq": 2, "event": "approve", "from_state": "review", "to_state": "done",
         "occurred_at": NOW, "payload": {"decision": "yes"}},
        {"seq": 1, "event": "submit", "from_state": "draft", "to_state": "review",
         "occurred_at": NOW, "payload": {}},
    ]


def test_export_validate_import():
    document = export_event_log(_events(), instance_id="i1", def_key="d", def_version="1.0")
    assert document["schema_version"] == CANONICAL_VERSION
    assert [event["seq"] for event in document["events"]] == [1, 2]
    assert document["events"][0]["occurred_at"] == NOW.isoformat()
    assert canonical_json({"b": 1, "a": NOW}) == b'{"a":"2026-01-01T00:00:00+00:00","b":1}'
    validate_event_log(document)

    inserted = []

    def insert(**kwargs):
        inserted.append(kwargs)
        return True

    assert import_event_log(document, tenant_id="t1", insert=insert) == 2
    assert inserted[0]["tenant_id"] == "t1"
    assert inserted[1]["payload"] == {"decision": "yes"}


def test_validation_errors():
    good = export_event_log(_events(), instance_id="i1", def_key="d", def_version="1")
    for bad in (
        [],
        {**good, "schema_version": 99},
        {key: value for key, value in good.items() if key != "checksum"},
        {**good, "events": "not-a-list"},
        {**good, "checksum": "bad"},
    ):
        with pytest.raises(EventLogError):
            validate_event_log(bad)


def test_unsupported_canonical_value_and_false_insert():
    with pytest.raises(EventLogError, match="unsupported canonical value"):
        canonical_json({"x": object()})
    document = export_event_log(_events(), instance_id="i1", def_key="d", def_version="1")
    assert import_event_log(document, tenant_id="t1", insert=lambda **kwargs: False) == 0


def test_each_required_field_is_checked():
    good = export_event_log(_events(), instance_id="i1", def_key="d", def_version="1")
    for key in ("instance_id", "def_key", "def_version", "events"):
        bad = {k: v for k, v in good.items() if k != key}
        with pytest.raises(EventLogError, match="missing event log field"):
            validate_event_log(bad)


def test_string_timestamps_are_preserved():
    events = [{**_events()[0], "occurred_at": "2026-01-01T00:00:00+00:00"}]
    document = export_event_log(events, instance_id="i1", def_key="d", def_version="1")
    assert document["events"][0]["occurred_at"] == "2026-01-01T00:00:00+00:00"
