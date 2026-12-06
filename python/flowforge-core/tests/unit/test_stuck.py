from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flowforge.engine.stuck import find_stuck


class Inst:
    def __init__(self, entered):
        self.state_entered_at = entered


def test_find_stuck():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    old = now - timedelta(hours=2)
    recent = now - timedelta(minutes=10)
    res = find_stuck([Inst(old), Inst(recent)], now=now, threshold_seconds=3600)
    assert len(res) == 1


def test_stuck_threshold():
    from flowforge.engine.stuck import stuck_threshold_seconds
    assert stuck_threshold_seconds(None) == 86400
    assert stuck_threshold_seconds(3600) == 86400
    assert stuck_threshold_seconds(100000) == 200000
