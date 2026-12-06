# M5 overview performance evidence

Command:

```
FLOWFORGE_TEST_PG_URL=postgresql://postgres@localhost:5432/postgres \
  uv run python scripts/bench/measure_ops_overview.py
```

The scratch database is seeded by `scripts/bench/ops_overview.sql`
(1,000,000 workflow instances plus the rollup, outbox, task and audit tables).
Recorded output:

```text
PLAN: Finalize Aggregate ... Parallel Index Only Scan using ix_instances_terminal_state on workflow_instances ...
M5 overview endpoint p95=186.07ms at 1,000,000 instances (target < 200ms)
stats={'total_instances': 1000000, 'active_instances': 500000, 'error_instances': 0, 'pending_tasks': 0, 'audit_today': 0, 'outbox_backlog': 0, 'throughput_24h': 12500, 'breach_24h': 37}
```

The endpoint reads all eight counts in one Postgres round trip; the covering
index makes the instance counts index-only scans.
