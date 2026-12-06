# Final M0-M7 named-unit audit

This audit re-checks every named path and named test case in the M0-M7 specs against the repository.

## M0-foundations

- Named paths: 20/20 present
- Named test cases: 1/1 found in test files

## M1-scheduling-sla-escalation

- Named paths: 24/24 present
- Named test cases: 0/0 found in test files

## M2-human-task-inbox

- Named paths: 28/28 present
- Named test cases: 0/0 found in test files

## M3-subworkflows

- Named paths: 16/16 present
- Named test cases: 0/0 found in test files

## M4-modeller

- Named paths: 12/12 present
- Named test cases: 0/0 found in test files

## M5-ops-console-operator

- Named paths: 18/18 present
- Named test cases: 0/0 found in test files

## M6-ai-design

- Named paths: 24/24 present
- Named test cases: 0/0 found in test files

## M7-ai-execution

- Named paths: 19/19 present
- Named test cases: 0/0 found in test files

## Acceptance evidence

| Criterion | Evidence |
| --- | --- |
| All named tests pass | `check_all.sh` 21/21, full pytest suite |
| Real Postgres scratch DB suites | `test_subworkflow_links.py`, `test_alembic_r4.py`, `test_alembic_r5.py`, `test_task_inbox.py`, `test_ops_actions.py`, `test_worker_pg_integration.py` |
| Canaries shown to fail once | `docs/audit-2026/canary-failure-evidence.md`, `docs/audit-2026/keyboard-canary-evidence.md` |
| Overview p95 under 200 ms at 1M instances | `docs/audit-2026/ops-overview-p95.md` |
| Ratchets, conformance, signoff | `make audit-2026` exit 0, 14/14 rows signed |
| Axe zero serious/critical | `js/flowforge-host-test/AXE_PASS.md`, `js/flowforge-ops-console/__tests__/axe.test.tsx` |
| docs-qa clean | docs/tasks.md, docs/modeller.md, docs/ops-console.md, docs/ai-design-assist.md, docs/ai-execution.md, audit evidence docs |
| Cross-runtime parity / byte-identical regen | `check_all.sh` parity and regeneration gates |

**Totals: 161/161 named paths and 1/1 named test cases verified; 0 paths and 0 test cases missing.**

The manual screen-reader checklist rows remain deliberately unrun, as specified; no result is claimed without a human pass.
