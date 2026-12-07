"""Postgres/SQLite-backed i18n catalog (U39)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

LANG_RE = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")


class SqlAlchemyCatalog:
    def __init__(self, session_factory: Any) -> None:
        self._sf = session_factory

    async def get(self, tenant_id: str, lang: str, key: str) -> str | None:
        self._validate(lang)
        async with self._sf() as session:
            row = (await session.execute(text(
                "SELECT value FROM i18n_catalog "
                "WHERE tenant_id=:tenant AND lang=:lang AND key=:key"
            ), {"tenant": tenant_id, "lang": lang, "key": key})).first()
        return str(row[0]) if row is not None else None

    async def upsert(self, tenant_id: str, lang: str, key: str, value: str) -> None:
        self._validate(lang)
        if not key or not value:
            raise ValueError("key and value are required")
        async with self._sf() as session:
            await session.execute(text(
                "INSERT OR REPLACE INTO i18n_catalog "
                "(tenant_id, lang, key, value, updated_at) VALUES "
                "(:tenant, :lang, :key, :value, :now)"
            ), {"tenant": tenant_id, "lang": lang, "key": key,
                "value": value, "now": datetime.now(timezone.utc)})
            await session.commit()

    @staticmethod
    def _validate(lang: str) -> None:
        if not LANG_RE.match(lang):
            raise ValueError(f"invalid language: {lang}")
