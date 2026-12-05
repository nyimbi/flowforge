-- FlowForge observability pack (PostgreSQL). Table names match the
-- flowforge-sqlalchemy and flowforge-audit-pg models.
--
-- Not covered: gate denials and blocked fires. fire() reports them in
-- FireResult.blocked only, and nothing writes them to the database, so no
-- view can read them. Persisting them is a separate change.

-- Run timeline: one row per transition, with the time since the previous
-- transition of the same instance.
CREATE OR REPLACE VIEW flowforge_run_timeline AS
SELECT
  e.tenant_id,
  e.instance_id,
  e.seq,
  e.event,
  e.transition_id,
  e.from_state,
  e.to_state,
  e.actor_user_id,
  e.occurred_at,
  e.occurred_at - LAG(e.occurred_at) OVER (PARTITION BY e.instance_id ORDER BY e.seq) AS step_duration
FROM workflow_events e;

-- Time spent in each state before leaving it.
CREATE OR REPLACE VIEW flowforge_state_durations AS
SELECT
  tenant_id,
  from_state AS state,
  COUNT(*) AS exits,
  AVG(EXTRACT(EPOCH FROM step_duration)) AS avg_seconds,
  MAX(EXTRACT(EPOCH FROM step_duration)) AS max_seconds
FROM flowforge_run_timeline
WHERE from_state IS NOT NULL AND step_duration IS NOT NULL
GROUP BY tenant_id, from_state;

-- Non-terminal instances and how long they have been idle. Instances that
-- wait on a timer, signal, or subworkflow are idle by design, so filter by
-- a threshold that fits the workflow, for example idle_seconds > 3600.
CREATE OR REPLACE VIEW flowforge_stuck_instances AS
SELECT
  i.id AS instance_id,
  i.tenant_id,
  i.def_key,
  i.def_version,
  i.state,
  i.updated_at,
  EXTRACT(EPOCH FROM (now() - i.updated_at)) AS idle_seconds
FROM workflow_instances i
WHERE i.terminal = false;

-- Outbox backlog per tenant and kind.
CREATE OR REPLACE VIEW flowforge_outbox_lag AS
SELECT
  tenant_id,
  kind,
  COUNT(*) FILTER (WHERE status = 'pending') AS pending,
  COUNT(*) FILTER (WHERE status = 'in_flight') AS in_flight,
  COUNT(*) FILTER (WHERE status = 'dead') AS dead_letters,
  EXTRACT(EPOCH FROM (now() - MIN(created_at) FILTER (WHERE status IN ('pending', 'in_flight')))) AS oldest_open_age_seconds
FROM outbox
GROUP BY tenant_id, kind;

-- Rows that have failed at least once and are not yet dispatched.
CREATE OR REPLACE VIEW flowforge_outbox_retries AS
SELECT
  id,
  tenant_id,
  kind,
  status,
  retries,
  last_error,
  created_at,
  locked_until AS next_attempt_at
FROM outbox
WHERE retries > 0 AND status <> 'dispatched';

-- Rows the worker gave up on.
CREATE OR REPLACE VIEW flowforge_dead_letters AS
SELECT
  id,
  tenant_id,
  kind,
  retries,
  last_error,
  created_at
FROM outbox
WHERE status = 'dead';

-- Recent audit events, newest first, from the append-only audit table.
CREATE OR REPLACE VIEW flowforge_audit_timeline AS
SELECT
  occurred_at,
  tenant_id,
  subject_kind,
  subject_id,
  kind,
  actor_user_id,
  payload
FROM ff_audit_events;
