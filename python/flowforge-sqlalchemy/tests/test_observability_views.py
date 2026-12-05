"""Observability views in docs/sql run against real PostgreSQL.

Skipped unless ``FLOWFORGE_TEST_PG_URL`` is set. Each run creates its own
schema, loads minimal copies of the production tables, applies the shipped
view definitions, and drops the schema afterwards. No other database object
is touched.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

asyncpg = pytest.importorskip("asyncpg")

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
VIEWS_SQL = Path(__file__).resolve().parents[3] / "docs" / "sql" / "flowforge_observability_views.sql"

_TABLES = """
CREATE TABLE workflow_instances (id text primary key, tenant_id text, def_key text, def_version text,
  subject_kind text, subject_id text, state text, terminal boolean, correlation_id text,
  created_at timestamptz, updated_at timestamptz);
CREATE TABLE workflow_events (id text primary key, tenant_id text, instance_id text, seq bigint,
  event text, from_state text, to_state text, transition_id text, actor_user_id text,
  payload jsonb, occurred_at timestamptz);
CREATE TABLE outbox (id text primary key, kind text, tenant_id text, body jsonb, status text,
  retries int, created_at timestamptz, locked_until timestamptz, last_error text,
  correlation_id text, dedupe_key text);
CREATE TABLE ff_audit_events (event_id text primary key, tenant_id text, actor_user_id text,
  kind text, subject_kind text, subject_id text, occurred_at timestamptz, payload jsonb,
  prev_sha256 text, row_sha256 text, ordinal bigint);
"""

_ROWS = """
INSERT INTO workflow_instances VALUES
  ('i1','t1','claim','1','claim','c1','review',false,NULL, now()-interval '3 hours', now()-interval '3 hours'),
  ('i2','t1','claim','1','claim','c2','done',true,NULL, now()-interval '1 day', now()-interval '1 day');
INSERT INTO workflow_events VALUES
  ('e1','t1','i1',1,'submit','draft','review','submit',NULL,'{}', now()-interval '3 hours'),
  ('e2','t1','i1',2,'approve','review','done','approve','u1','{}', now()-interval '1 hour');
INSERT INTO outbox VALUES
  ('o1','wf.notify','t1','{}','pending',0, now()-interval '2 hours', NULL, NULL, NULL, NULL),
  ('o2','wf.notify','t1','{}','pending',2, now()-interval '5 minutes', now()+interval '1 minute','boom','i1',NULL),
  ('o3','wf.signal','t1','{}','dead',5, now()-interval '1 day', NULL,'gave up',NULL,NULL),
  ('o4','wf.signal','t1','{}','dispatched',0, now(), NULL, NULL, NULL, NULL);
INSERT INTO ff_audit_events VALUES
  ('a1','t1','u1','wf.claim.transitioned','claim','c1', now()-interval '1 hour','{"to":"done"}',NULL,NULL,1);
"""


def _quote_ident(name: str) -> str:
    """Postgres identifier quoting. DDL cannot take bound parameters."""
    return '"' + name.replace('"', '""') + '"'


async def test_observability_views_report_the_loaded_state():
    if not PG_URL:
        pytest.skip("FLOWFORGE_TEST_PG_URL not set")
    schema = f"ff_obs_{uuid.uuid4().hex[:10]}"
    conn = await asyncpg.connect(PG_URL)
    try:
        await conn.execute("CREATE SCHEMA " + _quote_ident(schema) + "; SET search_path TO " + _quote_ident(schema) + ";")
        await conn.execute(_TABLES)
        await conn.execute(_ROWS)
        await conn.execute(VIEWS_SQL.read_text(encoding="utf-8"))

        state = await conn.fetchrow(
            "SELECT exits, round(avg_seconds) AS avg_s FROM flowforge_state_durations WHERE state = 'review'"
        )
        assert state["exits"] == 1
        assert state["avg_s"] == 7200

        stuck = await conn.fetch("SELECT instance_id FROM flowforge_stuck_instances")
        assert [r["instance_id"] for r in stuck] == ["i1"]

        lag = await conn.fetchrow(
            "SELECT pending, dead_letters FROM flowforge_outbox_lag WHERE kind = 'wf.notify'"
        )
        assert lag["pending"] == 2
        assert lag["dead_letters"] == 0

        assert await conn.fetchval("SELECT count(*) FROM flowforge_outbox_retries") == 2
        assert await conn.fetchval("SELECT count(*) FROM flowforge_dead_letters") == 1
        assert await conn.fetchval("SELECT count(*) FROM flowforge_audit_timeline") == 1
    finally:
        await conn.execute("DROP SCHEMA " + _quote_ident(schema) + " CASCADE")
        await conn.close()
