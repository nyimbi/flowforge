"""Redis and Postgres connectors against real servers.

Set FLOWFORGE_TEST_REDIS_URL and FLOWFORGE_TEST_PG_URL (a plain DSN such as
postgresql://user:pass@localhost/db, the same form the other packages use) to
run the live cases. Without
them the live cases skip. The unreachable-host cases always run.
"""

from __future__ import annotations

import os
import uuid

import pytest

from flowforge_connectors.postgres import PostgresQueryConnector
from flowforge_connectors.redis_conn import RedisConnector

REDIS_URL = os.environ.get("FLOWFORGE_TEST_REDIS_URL")
_PG_PLAIN = os.environ.get("FLOWFORGE_TEST_PG_URL")
# The SQLAlchemy connector needs the driver in the scheme.
PG_URL = _PG_PLAIN.replace("postgresql://", "postgresql+asyncpg://", 1) if _PG_PLAIN else None

needs_redis = pytest.mark.skipif(REDIS_URL is None, reason="FLOWFORGE_TEST_REDIS_URL not set")
needs_pg = pytest.mark.skipif(PG_URL is None, reason="FLOWFORGE_TEST_PG_URL not set")


@needs_redis
async def test_redis_set_then_get_round_trips_a_value() -> None:
    connector = RedisConnector(REDIS_URL)
    key = f"ff-test:{uuid.uuid4()}"
    assert (await connector.execute({"op": "set", "key": key, "value": "hello"})).ok is True
    result = await connector.execute({"op": "get", "key": key})
    assert result.ok is True
    assert result.data == {"value": "hello"}


@needs_redis
async def test_redis_set_with_a_ttl_is_accepted() -> None:
    connector = RedisConnector(REDIS_URL)
    key = f"ff-test:{uuid.uuid4()}"
    result = await connector.execute({"op": "set", "key": key, "value": "v", "ttl_seconds": 30})
    assert result.ok is True
    assert result.data == {"key": key}


@needs_redis
async def test_redis_lpush_returns_the_new_list_length() -> None:
    connector = RedisConnector(REDIS_URL)
    key = f"ff-test:{uuid.uuid4()}"
    first = await connector.execute({"op": "lpush", "key": key, "value": "a"})
    second = await connector.execute({"op": "lpush", "key": key, "value": "b"})
    assert first.data == {"list_length": 1}
    assert second.data == {"list_length": 2}


@needs_redis
async def test_redis_publish_reports_receiver_count() -> None:
    connector = RedisConnector(REDIS_URL)
    result = await connector.execute({"op": "publish", "channel": f"ff-test:{uuid.uuid4()}", "value": "ping"})
    assert result.ok is True
    assert result.data == {"receivers": 0}


async def test_redis_reports_an_unreachable_server_as_an_error_result() -> None:
    result = await RedisConnector("redis://127.0.0.1:1/0").execute({"op": "get", "key": "k"})
    assert result.ok is False
    assert result.error


def test_postgres_requires_a_dsn() -> None:
	with pytest.raises(ValueError, match="requires a DSN"):
		PostgresQueryConnector("")


async def test_redis_rejects_a_payload_without_a_known_op() -> None:
    result = await RedisConnector("redis://127.0.0.1:1/0").execute({"op": "flushall"})
    assert result.ok is False
    assert "unknown op" in (result.error or "")


@needs_pg
async def test_postgres_query_returns_rows_and_count() -> None:
    result = await PostgresQueryConnector(PG_URL).execute({"sql": "SELECT 1 AS n"})
    assert result.ok is True
    assert result.data == {"rows": [{"n": 1}], "count": 1}


@needs_pg
async def test_postgres_passes_bound_parameters() -> None:
    result = await PostgresQueryConnector(PG_URL).execute(
        {"sql": "SELECT CAST(:a AS int) + CAST(:b AS int) AS total", "params": {"a": 2, "b": 3}}
    )
    assert result.data == {"rows": [{"total": 5}], "count": 1}


@needs_pg
async def test_postgres_reports_a_bad_statement_as_an_error_result() -> None:
    result = await PostgresQueryConnector(PG_URL).execute({"sql": "SELECT * FROM no_such_table_ff"})
    assert result.ok is False
    assert result.error


async def test_postgres_reports_an_unreachable_server_as_an_error_result() -> None:
    dsn = "postgresql+asyncpg://nobody:nope@127.0.0.1:1/nodb"
    result = await PostgresQueryConnector(dsn).execute({"sql": "SELECT 1"})
    assert result.ok is False
    assert result.error


async def test_postgres_requires_sql_in_the_payload() -> None:
    result = await PostgresQueryConnector("postgresql+asyncpg://x@127.0.0.1:1/x").execute({})
    assert result.ok is False
    assert "'sql' required" in (result.error or "")
