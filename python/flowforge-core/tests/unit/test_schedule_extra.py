from __future__ import annotations

from datetime import datetime, timezone

import pytest

from flowforge.dsl.workflow_def import Trigger
from flowforge.engine.schedule import validate_trigger, first_fire_at, next_fire_after, preview


def _dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def test_validate_trigger_ok():
    validate_trigger(Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *"}))


def test_validate_trigger_no_expr():
    with pytest.raises(ValueError, match="cron trigger needs expr"):
        validate_trigger(Trigger.model_construct(id="x", kind="cron", expr=None, timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={}))


def test_validate_trigger_bad_fields():
    t = Trigger.model_construct(id="x", kind="cron", expr="0 2", timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    with pytest.raises(ValueError, match="5 fields"):
        validate_trigger(t)


def test_validate_trigger_bad_expr():
    t = Trigger.model_construct(id="x", kind="cron", expr="not a cron", timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    with pytest.raises(ValueError):
        validate_trigger(t)


def test_interval_first_and_next():
    t = Trigger.model_validate({"id": "x", "kind": "interval", "every_seconds": 60})
    assert first_fire_at(t, now=_dt("2026-01-01T00:00:00Z")) == _dt("2026-01-01T00:01:00Z")
    assert next_fire_after(t, after=_dt("2026-01-01T00:00:00Z")) == _dt("2026-01-01T00:01:00Z")


def test_once_without_at():
    t = Trigger.model_construct(id="x", kind="once", at=None, timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    assert first_fire_at(t, now=_dt("2026-01-01T00:00:00Z")) is None
    assert next_fire_after(t, after=_dt("2026-01-01T00:00:00Z")) is None


def test_once_naive_construct():
    t = Trigger.model_construct(id="x", kind="once", at=datetime(2026, 1, 2), timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    r = first_fire_at(t, now=_dt("2026-01-01T00:00:00Z"))
    assert r == datetime(2026, 1, 2, tzinfo=timezone.utc)


def test_unknown_kind():
    t = Trigger.model_construct(id="x", kind="bogus", timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    assert first_fire_at(t, now=_dt("2026-01-01T00:00:00Z")) is None
    assert next_fire_after(t, after=_dt("2026-01-01T00:00:00Z")) is None


def test_preview_once_breaks():
    t = Trigger.model_validate({"id": "x", "kind": "once", "at": "2026-01-02T00:00:00+00:00"})
    out = preview(t, now=_dt("2026-01-01T00:00:00Z"), count=5)
    assert len(out) == 1
