# UX Excellence audit

## Audit Run 2026-12-06

Mode: Remediate (dashboard and CLI). Telemetry, heatmaps and SUS instrumentation now ship (`python/flowforge-otel/src/flowforge_otel/telemetry.py`); validation with consenting users and session recordings remain `deferred(research-required)`. The code-level audit below is reproducible.

### Executive summary

The July 2026 audit was a snapshot. Since then the dashboard gained escaped rendering, CSS tokens with system-preference dark mode, semantic status pills, pagination, filtered lists, JSON APIs and a short-lived overview cache. This run closed the remaining structural gaps: skip link, main landmark, table captions and `scope="col"`, `aria-sort`, bound search, sort controls, focus-visible styling, a persisted theme toggle, and clearer empty-state guidance. The CLI gained `version`, `doctor`, `completion`, `--no-color` and shared Rich output/error helpers; `--verbose`/`--quiet` and some progress indicators already existed.

World-class claim: **not yet**. Instrumentation and the previously missing product capabilities now ship (see `docs/research/sota-parity/CAPABILITY_STATUS.md`). What remains needs humans or external infrastructure: actual SUS/heatmap/funnel validation with consenting users, native store binaries, and an end-to-end screen-reader pass (the sota-parity spec explicitly leaves that row unrun).

### Findings closed this run

| Severity | Finding | Fix | Evidence |
| --- | --- | --- | --- |
| P0 | No skip link or main landmark | Added skip link and `<main id="main" tabindex="-1">` | `python/flowforge-fastapi/src/flowforge_fastapi/dashboard.py`, `tests/test_dashboard_ux.py` |
| P1 | Tables had no captions or column scopes | `_table` emits `<caption>` and `scope="col"` | same |
| P1 | No sort affordance | Bound `sort` whitelist, `aria-sort`, sort select | same |
| P1 | No search on instance list | Bound `q` LIKE filter with guidance | same |
| P2 | Theme followed system only | Persisted `data-theme` toggle with focus styles | same |
| P2 | Empty states were dead ends | Added forward guidance and `role="status"` | same |
| P1 | CLI lacked lifecycle commands | `version`, `doctor`, `completion`, `--no-color` | `python/flowforge-cli/src/flowforge_cli/commands/lifecycle.py`, `tests/test_cli_ux.py` |

### Deferred

- `deferred(research-required)`: SUS, heatmap, funnel and session-recording validation. Instrumentation is implemented (`TelemetryCollector`, `funnel_counts`, `heatmap_bins`, `/research/sus`, `/research/report`, ops-console survey component). See [UX study protocol](../research/ux-study/README.md). No real user data or scores are claimed.
- `deferred(scope)`: native mobile task app, process mining, custom KPI builder, full BPMN 2.0, managed SaaS, blue/green deployment.
- `deferred(human-pass)`: screen-reader pass; sota-parity spec requires the row stay unrun.

### Design QA gate

- All dashboard states render: verified by HTML tests for populated and empty lists.
- Keyboard navigation: skip link, focus-visible and clickable rows with Enter/Space; browser e2e covers modeller keyboard flows.
- axe: ops-console views pass zero serious/critical; modeller browser axe spec passes.
- Reduced motion: dashboard CSS uses no layout-thrashing motion.
- Screen reader: **manual pass not run**, deliberately, per spec. Automated prerequisites are covered by `js/flowforge-ops-console/__tests__/screenreader.test.tsx` (accessible names, captions, scoped headers, live regions, natural focus order); axe has zero serious/critical violations.

### Verification (2026-12-06)

- `check_all.sh`: U24 gate PASSED (58 packages, 5113 tests).
- `make audit-2026`: exit 0; 14/14 signoff rows signed.
- `flowforge-fastapi` and `flowforge-cli`: 100% branch coverage (181 / 1086 tests).
- `docs-qa` on both new audit documents: 0 errors, 0 warnings.
