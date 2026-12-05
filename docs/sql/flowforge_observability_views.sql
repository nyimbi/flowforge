-- FlowForge observability pack (pgflow-inspired, SQL-first)
-- Adapt table names to your deployment.

-- Outbox lag / dead letters
CREATE OR REPLACE VIEW flowforge_outbox_health AS
SELECT
  kind,
  status,
  COUNT(*) AS rows,
  MIN(created_at) AS oldest_created_at,
  MAX(retries) AS max_retries
FROM outbox
GROUP BY kind, status;

-- Recent audit timeline
CREATE OR REPLACE VIEW flowforge_audit_timeline AS
SELECT
  created_at,
  tenant_id,
  subject_kind,
  subject_id,
  kind,
  actor_user_id,
  payload
FROM audit_log
ORDER BY created_at DESC;
