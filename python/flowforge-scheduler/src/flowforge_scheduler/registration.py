"""Outbox handler registration for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

from flowforge_outbox_pg.registry import HandlerRegistry

from .handlers import register_scheduler_handlers as _register


def register_scheduler_handlers(registry: HandlerRegistry, *, session_factory=None, instance_store=None) -> None:
    _register(registry, session_factory=session_factory, instance_store=instance_store)
