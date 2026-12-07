"""CatalogPort — host-editable translation catalogs."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class CatalogPort(Protocol):
    async def get(self, tenant_id: str, lang: str, key: str) -> str | None: ...

    async def upsert(self, tenant_id: str, lang: str, key: str, value: str) -> None: ...
