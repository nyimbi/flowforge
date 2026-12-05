"""UUID helpers for FlowForge (G-06)."""

from __future__ import annotations

import uuid6


def new_id() -> str:
	return str(uuid6.uuid7())
