# CLAUDE.md — FlowForge

Portable hexagonal workflow framework — JSON DSL + two-phase fire engine + host-wired ports, Python + TypeScript monorepo. (Package metadata: 0.5.x; see CHANGELOG for released changes.)

*Inherits `~/.claude/CLAUDE.md` and `~/src/pjs/CLAUDE.md`. Additions below only.*

## Stack
- Python `uv` workspace (`python/`): 15 strategic packages ship; 30 `flowforge-jtbd-<domain>` packages are `package=false` until E-48a (rebrand) or E-48b (SME review) — do not flip without that gate.
- JS `pnpm` workspace (`js/`): 7 packages. Run pnpm commands from inside `js/`. Never mix workspaces.
- Public spec: `llocal.com/flowforge/`; GitHub: `nyimbi/flowforge`

## Commands
```bash
uv sync && (cd js && pnpm install --frozen-lockfile)
bash scripts/check_all.sh          # full U24 gate — CI source of truth
make audit-2026                    # all audit suites
make audit-2026-conformance-p0     # P0 architectural invariants only
uv run pytest python/flowforge-core/tests -q
uv run flowforge --help            # Typer CLI: validate, simulate, replay, jtbd-generate, …
```

## Gotchas
- `flowforge-core` is **I/O-free** — port ABCs are wired via `flowforge.config.PORT_NAMES` (tenancy, rbac, audit, outbox, documents, money, settings, signing, notification, rls, metrics, tasks, grants, entity_registry, tracing, analytics). Conformance tests enforce zero I/O deps — don't add any.
- Two-phase fire: Phase 1 evaluates guards → picks one transition (no `eval`, operator registry frozen at init per E-35). Phase 2 commits effects + audit. Concurrent fires raise `ConcurrentFireRejected` (E-32/C-04). Phase-2 failure restores pre-fire snapshot.
- Expression evaluator runs in **both** Python and TS; the cross-runtime fixture (`tests/cross_runtime/fixtures/expr_parity_v2.json`) must stay in parity. Adding an operator requires updating both runtimes + the fixture + invariant count.
- JTBD generation output must be **byte-identical** on regen; `scripts/check_all.sh` step 8 diffs `examples/*/generated/` against a fresh regen and fails on any drift.
- Three non-negotiable CI gates on every PR: **ratchets** (no `FLOWFORGE_SIGNING_SECRET` defaults, no f-string/format/% SQL, no `==` HMAC — use `hmac.compare_digest`, no `except Exception: pass`); **conformance** (8 P0/P1 architectural invariants); **signoff** (every audit finding has a test in `tests/audit_2026/` and a row in `docs/audit-2026/signoff-checklist.md`).
- Test location enforced by E-68: cross-package tests go in `tests/<layer>/`; per-package in `python/<pkg>/tests/`.
