from __future__ import annotations

from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_scheduler.registration import register_scheduler_handlers


def test_registration():
    r = HandlerRegistry()
    register_scheduler_handlers(r)
    assert "wf.timer.fire" in r.list_kinds()
    assert "wf.schedule.fire" in r.list_kinds()
    assert "wf.escalation.action" in r.list_kinds()
