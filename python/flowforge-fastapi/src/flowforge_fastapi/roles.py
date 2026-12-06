"""Ops role bundles (M5 U5-7, O-09)."""

from __future__ import annotations

from typing import Any

ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "executive": ("workflow.overview.read",),
    "manager": (
        "workflow.overview.read",
        "workflow.task.read",
        "workflow.task.reassign",
    ),
    "operator": (
        "workflow.overview.read",
        "workflow.ops.act",
        "workflow.task.read",
    ),
}


async def register_roles(rbac: Any) -> list[str]:
    """Register every permission used by the role bundles; idempotent."""
    registered: list[str] = []
    for permissions in ROLE_PERMISSIONS.values():
        for permission in permissions:
            if permission not in registered:
                registered.append(permission)
            await rbac.register_permission(permission, f"flowforge ops: {permission}")
    return registered


def permissions_for(role: str) -> tuple[str, ...]:
    return ROLE_PERMISSIONS.get(role, ())
