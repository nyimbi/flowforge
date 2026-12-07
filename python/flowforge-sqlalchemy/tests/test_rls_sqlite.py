"""U28: SQLite tenant scoping never silently skips the predicate."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_sqlalchemy.rls_sqlite import (
    RlsViolation,
    TenantScopedSession,
    assert_tenant_scoped,
    scoped_select,
)


class _Session:
    def __init__(self):
        self.calls = []
        self.committed = False

    async def execute(self, statement, params=None):
        self.calls.append((statement, params))
        return "ok"

    async def commit(self):
        self.committed = True

    def other(self):
        return "passthrough"


def test_wrapper_requires_tenant_and_scopes_execute():
    raw = _Session()
    scoped = TenantScopedSession(raw, "t1")
    assert scoped.other() == "passthrough"
    statement = text("SELECT * FROM x WHERE tenant_id = :tenant_id")
    assert asyncio.run(scoped.execute(statement, {"extra": 1})) == "ok"
    assert raw.calls[0][1] == {"extra": 1, "tenant_id": "t1"}
    asyncio.run(scoped.commit())
    assert raw.committed is True
    with pytest.raises(ValueError, match="tenant_id"):
        TenantScopedSession(raw, "")


def test_missing_predicate_rejected():
    statement = text("SELECT * FROM x")
    with pytest.raises(RlsViolation, match="tenant predicate missing"):
        assert_tenant_scoped(statement, "t1")
    with pytest.raises(RlsViolation, match="tenant predicate missing"):
        asyncio.run(TenantScopedSession(_Session(), "t1").execute(statement))


def test_scoped_select_and_real_sqlite():
    assert "tenant_id = :tenant_id" in str(scoped_select("workflow_instances", tenant_id="t1"))
    with pytest.raises(ValueError, match="invalid table name"):
        scoped_select("x;DROP", tenant_id="t1")

    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.execute(text(
                "CREATE TABLE things (tenant_id TEXT, name TEXT)"
            ))
            await conn.execute(text(
                "INSERT INTO things VALUES ('t1','a'), ('t2','b')"
            ))
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            scoped = TenantScopedSession(session, "t1")
            rows = await scoped.execute(scoped_select("things", tenant_id="t1"))
            assert [row[1] for row in rows] == ["a"]
        await engine.dispose()

    asyncio.run(run())


def test_postgres_binder_unchanged():
    from flowforge_sqlalchemy import PgRlsBinder

    assert PgRlsBinder is not None


def test_bound_tenant_mismatch_rejected():
    statement = text("SELECT * FROM x WHERE tenant_id = :tenant_id").bindparams(tenant_id="t2")
    with pytest.raises(RlsViolation, match="tenant predicate mismatch"):
        assert_tenant_scoped(statement, "t1")
