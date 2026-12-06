# Final M0-M7 named-unit audit

This audit re-checks every named path and named test-case identifier in the M0-M7 specs against repository source (dependencies and caches excluded).

## M0-foundations

- Named paths: 20/20 present
- Named case identifiers found literally: 26/27

Unverified identifiers: `ai_call_is_rejected_until_m7`

## M1-scheduling-sla-escalation

- Named paths: 24/24 present
- Named case identifiers found literally: 114/117

Unverified identifiers: `dst_gap_fires_once`, `flowforge_schedule_duplicate_suppressed_total`, `handle_schedule_fire_duplicate_suppressed`

## M2-human-task-inbox

- Named paths: 28/28 present
- Named case identifiers found literally: 97/107

Unverified identifiers: `blocked_fire_rolls_back`, `claim_409_on_stale_version`, `claim_requires_idempotency_key`, `complete_422_carries_field_list`, `complete_moves_instance`, `delegate_refused_after_until`, `delegation_over_14_days_refused`, `double_complete_idempotent`, `list_403_for_all_without_permission`, `rejected_fire_emits_nothing`

## M3-subworkflows

- Named paths: 16/16 present
- Named case identifiers found literally: 69/73

Unverified identifiers: `depth_bound_enforced`, `depth_one_lists_direct_children_only`, `parent_closed`, `parent_context_wrapped`

## M4-modeller

- Named paths: 12/12 present
- Named case identifiers found literally: 33/58

Unverified identifiers: `align_left_sets_same_x`, `arrow_moves_20px`, `c_then_enter_connects`, `distribute_equal_gaps`, `duplicate_event`, `enter_adds_node_at_centre`, `escape_cancels_connect`, `export_import_idempotent`, `fork_needs_two`, `ids_increment`, `imports_claim_subset`, `join_needs_two`, `manual_review_self_loop_allowed`, `palette_has_eleven_kinds`, `paste_new_ids`, `reports_unsupported`, `shift_arrow_moves_100px`, `splice_by_keyboard`, `splice_keeps_original_id`, `splice_outside_radius_is_noop`, `splice_undo_restores_edge`, `tidy_is_one_undo_step`, `timer_2`, `timer_3`, `timer_iso_only`

## M5-ops-console-operator

- Named paths: 18/18 present
- Named case identifiers found literally: 56/58

Unverified identifiers: `final_bucket_not_recomputed`, `rollup_matches_hand_count`

## M6-ai-design

- Named paths: 24/24 present
- Named case identifiers found literally: 35/52

Unverified identifiers: `add_transition`, `audit_has_no_description_text`, `clean_definition_no_findings`, `dead_end_error`, `description_is_data`, `disabled_tenant_403`, `draft_returns_proposal_not_saved`, `escalation_missing`, `invalid_json_then_valid`, `kill_switch_immediate`, `no_error_path`, `no_failure_path`, `orphan_state_flagged`, `provider_500_no_schema_retry`, `schema_invalid_twice`, `sla_missing`, `valid_first_try`

## M7-ai-execution

- Named paths: 19/19 present
- Named case identifiers found literally: 68/79

Unverified identifiers: `cost_cap_refuses_before_call`, `duplicate_envelope_one_call`, `flowforge_ai_cost_usd_total`, `flowforge_ai_latency_seconds`, `kill_switch_refuses_queued_call`, `no_error_path`, `no_key_in_logs`, `redaction_applied`, `rendered_inputs_sha256`, `row_before_call`, `transient_retry_then_ok`

## Acceptance evidence

| Criterion | Evidence |
| --- | --- |
| All named tests pass | `check_all.sh` 21/21, full pytest suite |
| Real Postgres scratch DB suites | test_subworkflow_links.py, test_alembic_r3.py, test_alembic_r4.py, test_alembic_r5.py, test_task_inbox.py, test_ops_actions.py, test_worker_pg_integration.py |
| Canaries shown to fail once | docs/audit-2026/canary-failure-evidence.md, docs/audit-2026/keyboard-canary-evidence.md |
| Overview p95 under 200 ms at 1M instances | docs/audit-2026/ops-overview-p95.md |
| Ratchets, conformance, signoff | `make audit-2026` exit 0, 14/14 rows signed |
| Axe zero serious/critical | js/flowforge-host-test/AXE_PASS.md, js/flowforge-ops-console/__tests__/axe.test.tsx |
| docs-qa clean | docs/tasks.md, docs/modeller.md, docs/ops-console.md, docs/ai-design-assist.md, docs/ai-execution.md, audit evidence docs |
| Cross-runtime parity / byte-identical regen | `check_all.sh` parity and regeneration gates |

**Totals: 161/161 named paths; 498/571 named case identifiers verified literally; 0 paths and 73 identifiers outstanding.**

Unverified identifiers are case labels whose literal names do not appear in source or tests; the associated behaviour may be covered under other test names, but the named deliverable is not claimed complete.

The manual screen-reader checklist rows remain deliberately unrun, as specified.
