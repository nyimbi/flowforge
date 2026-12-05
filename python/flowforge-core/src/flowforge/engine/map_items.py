"""Helpers for fork_items/map fan-out aggregation.

Outbox rows provide isolated per-item retries. This module provides a
deterministic in-context aggregation contract for hosts/workers.
"""

from __future__ import annotations

from typing import Any


def record_map_item_result(
	context: dict[str, Any],
	*,
	map_key: str,
	index: int,
	total: int,
	value: Any,
) -> dict[str, Any]:
	"""Record one map item result; returns aggregate state."""
	state = context.setdefault("__map__", {}).setdefault(
		map_key,
		{"total": total, "results": [None] * total, "completed": 0, "status": "pending"},
	)
	if index < 0 or index >= total:
		raise IndexError(f"map item index {index} out of range for total {total}")
	if state["results"][index] is None and state.get("_seen", [False] * total)[index] is False:
		state["completed"] += 1
	seen = state.setdefault("_seen", [False] * total)
	if len(seen) != total:
		seen[:] = [False] * total
		state["completed"] = 0
		state["results"] = [None] * total
	if not seen[index]:
		seen[index] = True
		state["completed"] = sum(1 for x in seen if x)
	state["results"][index] = value
	state["total"] = total
	state["status"] = "completed" if state["completed"] == total else "pending"
	return state
