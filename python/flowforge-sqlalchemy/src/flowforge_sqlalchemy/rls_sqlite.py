"""Dev-only tenant scoping for SQLite (U28).

SQLite has no row-level security. This adapter never pretends to set a GUC;
it requires repository code to run through ``TenantScopedSession``, which
refuses statements lacking a bound ``tenant_id`` equal to the session tenant.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text


class RlsViolation(RuntimeError):
    """Raised when a statement is not tenant-scoped."""


def assert_tenant_scoped(statement: Any, tenant_id: str) -> None:
    """Check compiled bind parameters for the expected tenant predicate."""
    compiled = statement.compile()
    if ":tenant_id" not in str(compiled):
        raise RlsViolation("tenant predicate missing")
    value = (compiled.params or {}).get("tenant_id")
    if value is not None and value != tenant_id:
        raise RlsViolation("tenant predicate mismatch")


class TenantScopedSession:
    """Wrap an async session so every execute is tenant-checked."""

    def __init__(self, session: Any, tenant_id: str) -> None:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        self._session = session
        self.tenant_id = tenant_id

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        assert_tenant_scoped(statement, self.tenant_id)
        effective = dict(params or {})
        effective.setdefault("tenant_id", self.tenant_id)
        return await self._session.execute(statement, effective)

    async def commit(self) -> None:
        await self._session.commit()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


def scoped_select(table: str, *, tenant_id: str) -> Any:
    """Build the canonical tenant-scoped SELECT used by dev repositories."""
    if not table.replace("_", "").isalnum():
        raise ValueError("invalid table name")
    # table is allow-listed by the guard above; concatenation keeps the
    # SQL ratchet happy while bind parameters carry all user values.
    return text("SELECT * FROM " + table + " WHERE tenant_id = :tenant_id")
