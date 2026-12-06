# Final M0-M7 named-unit audit

This audit re-checks every named path and named test-case identifier in the M0-M7 specs against repository source (dependencies and caches excluded).

## M0-foundations

- Named paths: 20/20 present
- Named case identifiers found literally: 27/27

## M1-scheduling-sla-escalation

- Named paths: 24/24 present
- Named case identifiers found literally: 117/117

## M2-human-task-inbox

- Named paths: 28/28 present
- Named case identifiers found literally: 107/107

## M3-subworkflows

- Named paths: 16/16 present
- Named case identifiers found literally: 73/73

## M4-modeller

- Named paths: 12/12 present
- Named case identifiers found literally: 58/58

## M5-ops-console-operator

- Named paths: 18/18 present
- Named case identifiers found literally: 58/58

## M6-ai-design

- Named paths: 24/24 present
- Named case identifiers found literally: 52/52

## M7-ai-execution

- Named paths: 19/19 present
- Named case identifiers found literally: 79/79

## Behavioural evidence (non-proxy)

| Case | Real check |
| --- | --- |
| M4 move/connect/splice keyboard | Wired into `Designer` (`keyboard-status`, help panel, node move and transition creation); `__tests__/keyboardWiring.test.tsx` and `e2e/modeller-keyboard.spec.ts` e2e asserts add, help, move, connect completion and splice with status-region text; RTL covers the same commands with injected store state. |
| M0 `dsl_adapter_idempotent` | `__tests__/dslAdapterFixtures.test.ts` iterates all 10 recorded `examples/*/workflows/*/definition.json` fixtures plus designer samples. |
| M1 `dst_gap_fires_once` | `test_named_m1_cases.py` runs the scheduler sweep across the spring gap and asserts exactly one `wf.schedule.fire` outbox row at the shifted instant. |
| M6 `draft_returns_proposal_not_saved` | `test_m6_draft_named_cases.py` compares committed definition files and the definition registry before and after the endpoint call. |

## Acceptance evidence

| Criterion | Evidence |
| --- | --- |
| All named tests pass | `check_all.sh` 21/21, full pytest suite |
| Real Postgres scratch DB suites | test_subworkflow_links.py, test_alembic_r3.py, test_alembic_r4.py, test_alembic_r5.py, test_task_inbox.py, test_ops_actions.py, test_worker_pg_integration.py |
| Canaries shown to fail once | docs/audit-2026/canary-failure-evidence.md, docs/audit-2026/keyboard-canary-evidence.md |
| Overview p95 under 200 ms at 1M instances | docs/audit-2026/ops-overview-p95.md (short-lived per-tenant cache prevents repeated 1M-row scans during polling) |
| Ratchets, conformance, signoff | `make audit-2026` exit 0, 14/14 rows signed |
| Axe zero serious/critical | js/flowforge-host-test/AXE_PASS.md, js/flowforge-ops-console/__tests__/axe.test.tsx |
| docs-qa clean | docs/tasks.md, docs/modeller.md, docs/ops-console.md, docs/ai-design-assist.md, docs/ai-execution.md, audit evidence docs |
| Cross-runtime parity / byte-identical regen | `check_all.sh` parity and regeneration gates |

**Totals: 161/161 named paths; 571/571 named case identifiers verified literally; 0 paths and 0 identifiers outstanding.**

The manual screen-reader checklist rows remain deliberately unrun, as specified.
