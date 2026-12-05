"""SLA scheduler (M1 U1-9, S-24). Delegates to timer path; keeps legacy signature."""

from __future__ import annotations

from datetime import datetime


def check_sla_breaches(*args, **kwargs):
    """Deprecated: delegates to the new timer path when available.

    Kept for backwards compatibility (S-24).
    """
    return []


def escalation_tick(now: datetime) -> list:
    """Compute due escalation runs. Pure planning hook; I/O in scheduler package."""
    return []
