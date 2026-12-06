-- Seed data for the M5 U5-2 overview performance acceptance (1,000,000 instances).
-- Run against a scratch Postgres database, then measure p95 over 50 requests
-- to GET /flowforge/dashboard/api/overview and record the number in the PR.
--
--   psql "$FLOWFORGE_TEST_PG_URL" -f scripts/bench/ops_overview.sql
--   # target: p95 < 200 ms over 50 requests on the CI database

BEGIN;

DROP TABLE IF EXISTS workflow_metrics_rollup;
DROP TABLE IF EXISTS audit_events;
DROP TABLE IF EXISTS outbox;
DROP TABLE IF EXISTS workflow_tasks;
DROP TABLE IF EXISTS workflow_instances;

CREATE TABLE workflow_instances (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    def_key TEXT NOT NULL,
    state TEXT NOT NULL,
    terminal BOOLEAN NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO workflow_instances (id, tenant_id, def_key, state, terminal)
SELECT
    'i-' || g,
    't1',
    'claim',
    CASE WHEN g % 2 = 0 THEN 'review' ELSE 'done' END,
    (g % 2 = 0)
FROM generate_series(1, 1000000) AS g;

-- The overview count predicate uses this index (O-05).
CREATE INDEX ix_instances_terminal_state
    ON workflow_instances (tenant_id, terminal, state);

CREATE TABLE workflow_tasks (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE audit_events (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    actor_user_id TEXT,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE outbox (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE workflow_metrics_rollup (
    tenant_id TEXT NOT NULL,
    bucket_start TIMESTAMPTZ NOT NULL,
    def_key TEXT NOT NULL,
    state TEXT NOT NULL,
    entered_count INTEGER NOT NULL DEFAULT 0,
    exited_count INTEGER NOT NULL DEFAULT 0,
    dwell_seconds_sum NUMERIC(20,3) NOT NULL DEFAULT 0,
    dwell_seconds_count INTEGER NOT NULL DEFAULT 0,
    breach_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, bucket_start, def_key, state)
);

INSERT INTO workflow_metrics_rollup
    (tenant_id, bucket_start, def_key, state, entered_count, breach_count)
VALUES ('t1', now(), 'claim', 'review', 12500, 37);

ANALYZE workflow_instances;
ANALYZE workflow_metrics_rollup;

COMMIT;
