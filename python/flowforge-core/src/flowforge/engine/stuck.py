"""Stuck instance detection (M5 O-04). Pure."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def find_stuck(instances: list[Any], *, now: datetime, threshold_seconds: int = 3600) -> list[Any]:
    out = []
    for inst in instances:
        entered = getattr(inst, "state_entered_at", None)
        if entered is None:
            continue
        if (now - entered).total_seconds() >= threshold_seconds:
            out.append(inst)
    return out
