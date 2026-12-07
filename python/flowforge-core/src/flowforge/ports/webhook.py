"""WebhookPort — host-validated outbound check for `custom_webhook` gates."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class WebhookPort(Protocol):
    async def check(
        self,
        *,
        url: str,
        method: str,
        headers: dict[str, str],
        body: dict[str, Any],
        context: dict[str, Any],
    ) -> bool:
        """Return True when the remote policy accepts the transition."""
        ...
