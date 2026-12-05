from __future__ import annotations

from datetime import datetime, timezone

from flowforge.dsl.workflow_def import Trigger
from flowforge.engine.schedule import first_fire_at, next_fire_after, preview, classify_misfire


def _dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def test_cron_daily_utc():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *"})
    r = first_fire_at(t, now=_dt("2026-03-01T00:00:00Z"))
    assert r == _dt("2026-03-01T02:00:00Z"), r


def test_cron_strictly_after():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *"})
    r = next_fire_after(t, after=_dt("2026-03-01T02:00:00Z"))
    assert r == _dt("2026-03-02T02:00:00Z"), r


def test_cron_zone_berlin():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "timezone": "Europe/Berlin"})
    r = first_fire_at(t, now=_dt("2026-03-01T00:00:00Z"))
    assert r == _dt("2026-03-01T01:00:00Z"), r


def test_dst_spring_gap():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "30 2 * * *", "timezone": "Europe/Berlin"})
    r = first_fire_at(t, now=_dt("2026-03-28T12:00:00Z"))
    print("spring_gap result:", r)
    assert r == _dt("2026-03-29T01:00:00Z"), r


def test_dst_fall_overlap():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "30 2 * * *", "timezone": "Europe/Berlin"})
    r = first_fire_at(t, now=_dt("2026-10-24T12:00:00Z"))
    print("fall_overlap result:", r)
    assert r == _dt("2026-10-25T00:30:00Z"), r


def test_interval_adds_seconds():
    t = Trigger.model_validate({"id": "x", "kind": "interval", "every_seconds": 3600})
    r = next_fire_after(t, after=_dt("2026-03-01T00:00:00Z"))
    assert r == _dt("2026-03-01T01:00:00Z"), r


def test_once_future():
    t = Trigger.model_validate({"id": "x", "kind": "once", "at": "2026-06-01T00:00:00+02:00"})
    r = first_fire_at(t, now=_dt("2026-05-31T00:00:00Z"))
    assert r == _dt("2026-05-31T22:00:00Z"), r


def test_once_past():
    t = Trigger.model_validate({"id": "x", "kind": "once", "at": "2026-06-01T00:00:00+02:00"})
    r = first_fire_at(t, now=_dt("2026-06-02T00:00:00Z"))
    assert r is None


def test_preview_five():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *"})
    r = preview(t, now=_dt("2026-03-01T00:00:00Z"), count=5)
    assert len(r) == 5
    assert all(r[i] < r[i+1] for i in range(4))


def test_misfire_on_time():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "misfire_grace_seconds": 300})
    r = classify_misfire(t, fire_at=_dt("2026-03-01T01:59:50Z"), now=_dt("2026-03-01T02:00:00Z"))
    assert r == "fire"


def test_misfire_late_fire_once():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "misfire": "fire_once", "misfire_grace_seconds": 300})
    r = classify_misfire(t, fire_at=_dt("2026-03-01T01:50:00Z"), now=_dt("2026-03-01T02:10:00Z"))
    assert r == "fire_misfired"


def test_misfire_late_skip():
    t = Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "misfire": "skip", "misfire_grace_seconds": 300})
    r = classify_misfire(t, fire_at=_dt("2026-03-01T01:50:00Z"), now=_dt("2026-03-01T02:10:00Z"))
    assert r == "skip"
