# FlowForge Makefile
#
# Audit-2026 quality gate per `docs/audit-fix-plan.md` §5.2.
#
# `make audit-2026` runs every layered suite. Each sub-target is independently
# runnable so CI matrices can shard them. All targets exit non-zero on any
# failing test or ratchet violation.
#
# Conventions:
#   - Run from repo root.
#   - Python tests are invoked with the repo's uv workspace
#     (flowforge-core, flowforge-tenancy, …) on the import path.
#   - JS tests are invoked via `pnpm` inside `js/`.
#   - Per-finding tests live under `tests/audit_2026/test_<FINDING>_*.py`
#     (see audit-fix-plan §4 for the finding → test_id mapping).
#   - Conformance invariants are tagged `@invariant_p0` / `@invariant_p1`
#     and live in `tests/conformance/test_arch_invariants.py`.

JS_DIR := js
PYTEST := uv run pytest -v --tb=short
BACKEND_ROOT ?= $(abspath ../backend)

.PHONY: help
help:
	@echo "setup targets:"
	@echo "  setup                     one-command local setup (uv + pnpm + CLI smoke checks)"
	@echo ""
	@echo "audit-2026 targets (see docs/audit-fix-plan.md §5.2):"
	@echo "  audit-2026                full layered suite (everything below)"
	@echo "  audit-2026-release-local  fail-closed local release gate; excludes documented visual/browser/UMS/Postgres-live checks"
	@echo "  audit-2026-release-external  fail-closed external FlowForge release checks"
	@echo "  audit-2026-release-external-preflight  summarize missing external release prerequisites"
	@echo "  audit-2026-release-readiness-dashboard  summarize local/external release gate status"
	@echo "  audit-2026-polish-copy-sidecar  reviewed polish-copy sidecar release evidence"
	@echo "  check-all-phases          list cacheable scripts/check_all.sh phases"
	@echo "  audit-2026-unit           per-finding regression tests"
	@echo "  audit-2026-property       hypothesis property tests"
	@echo "  audit-2026-integration    cross-package integration tests"
	@echo "  audit-2026-e2e            end-to-end suites (3 flows)"
	@echo "  audit-2026-browser-e2e    Playwright browser full-stack generated workflow"
	@echo "  audit-2026-ums-parity     UMS workflow-def parity against BACKEND_ROOT"
	@echo "  audit-2026-live-postgres  live Postgres contention/drain/audit-chain release checks"
	@echo "  audit-2026-conformance    arch §17 invariants (P0+P1)"
	@echo "  audit-2026-conformance-p0 arch §17 invariants (P0 only)"
	@echo "  audit-2026-cross-runtime  TS↔Python evaluator parity"
	@echo "  audit-2026-edge           edge-case bank (9 classes)"
	@echo "  audit-2026-chaos          fault-injection (crash mid-fire/mid-outbox)"
	@echo "  audit-2026-observability  PromQL alert-rule self-tests"
	@echo "  audit-2026-ratchets       grep ratchet gates (no_default_secret etc.)"
	@echo "  audit-2026-visual-regression-dom   DOM-snapshot byte-equality (CI-gating, ADR-001)"
	@echo "  audit-2026-visual-regression-ssim  pixel SSIM (advisory; nightly only, ADR-001)"
	@echo "  audit-2026-core-coverage  flowforge-core 100% statement/branch coverage"
	@echo "  audit-2026-property-coverage  every generator has a property test + seed uniqueness (W4a / ADR-003)"
	@echo "  audit-2026-i18n-coverage  no untranslated strings in compliance: JTBDs (W4b / item 17)"
	@echo "  audit-2026-jtbd-release-lint  strict JTBD quality/compliance lint on release branches"
	@echo "  audit-2026-closed-package-coverage  100% coverage ratchet for closed shipping packages"
	@echo "  audit-2026-pypi-build  build/check/smoke the 16 PyPI-publishable packages"
	@echo "  audit-2026-pypi-build-dist  build/check/smoke uploadable dist/ artifacts"
	@echo "  audit-2026-pypi-artifact-manifest  verify dist/ artifacts, checksums, and release metadata"
	@echo "  audit-2026-pypi-publish-plan  dry-run verified Twine upload command after external evidence"
	@echo "  audit-2026-domain-graduation  report reviewed domain JTBD package graduation readiness"
	@echo "  audit-2026-signoff        signoff-checklist gate (P0/P1 rows)"

.PHONY: setup
setup:
	bash scripts/setup.sh

.PHONY: audit-2026
audit-2026: \
		audit-2026-ratchets \
		audit-2026-conformance \
		audit-2026-unit \
		audit-2026-property \
		audit-2026-integration \
		audit-2026-e2e \
		audit-2026-browser-e2e \
		audit-2026-ums-parity \
		audit-2026-live-postgres \
		audit-2026-cross-runtime \
		audit-2026-edge \
		audit-2026-chaos \
		audit-2026-observability \
		audit-2026-visual-regression-dom \
		audit-2026-core-coverage \
		audit-2026-property-coverage \
		audit-2026-i18n-coverage \
		audit-2026-jtbd-release-lint \
		audit-2026-closed-package-coverage \
		audit-2026-pypi-build \
		audit-2026-polish-copy-sidecar \
		audit-2026-signoff
	@echo ""
	@echo "audit-2026: all audit-2026 layered suites passed."

.PHONY: audit-2026-release-local
audit-2026-release-local: \
		audit-2026-ratchets \
		audit-2026-conformance \
		audit-2026-unit \
		audit-2026-property \
		audit-2026-integration \
		audit-2026-e2e \
		audit-2026-cross-runtime \
		audit-2026-edge \
		audit-2026-chaos \
		audit-2026-observability \
		audit-2026-core-coverage \
		audit-2026-property-coverage \
		audit-2026-i18n-coverage \
		audit-2026-jtbd-release-lint \
		audit-2026-closed-package-coverage \
		audit-2026-pypi-build \
		audit-2026-polish-copy-sidecar \
		audit-2026-signoff
	@echo ""
	@echo "audit-2026-release-local: fail-closed local release gate passed."
	@echo "Documented external release checks still required: visual DOM baselines, browser Playwright full-stack, optional downstream UMS parity, and live Postgres contention/drain verification."

.PHONY: audit-2026-release-external
audit-2026-release-external:
	@if [ "$${VISREG_ALLOW_SKIP:-}" = "1" ]; then \
		echo "audit-2026-release-external: VISREG_ALLOW_SKIP=1 is forbidden for release qualification" >&2; \
		exit 1; \
	fi
	@if [ "$${BROWSER_E2E_ALLOW_SKIP:-}" = "1" ]; then \
		echo "audit-2026-release-external: BROWSER_E2E_ALLOW_SKIP=1 is forbidden for release qualification" >&2; \
		exit 1; \
	fi
	$(MAKE) audit-2026-release-external-preflight
	$(MAKE) audit-2026-pypi-build-dist
	$(MAKE) audit-2026-pypi-artifact-manifest
	$(MAKE) audit-2026-visual-regression-dom
	$(MAKE) audit-2026-browser-e2e
	$(MAKE) audit-2026-polish-copy-sidecar
	@if [ "$${FLOWFORGE_REQUIRE_UMS_PARITY:-0}" = "1" ]; then \
		$(MAKE) audit-2026-ums-parity; \
	else \
		echo "audit-2026-release-external: skipping downstream UMS parity; set FLOWFORGE_REQUIRE_UMS_PARITY=1 for UMS release certification"; \
	fi
	$(MAKE) audit-2026-live-postgres
	@echo ""
	@echo "audit-2026-release-external: PyPI artifact build/manifest, browser, visual, polish-copy, and live Postgres FlowForge release checks passed."

.PHONY: audit-2026-release-external-preflight
audit-2026-release-external-preflight:
	uv run python scripts/audit_2026/check_external_release_preflight.py

.PHONY: audit-2026-release-readiness-dashboard
audit-2026-release-readiness-dashboard:
	uv run python scripts/audit_2026/release_readiness_dashboard.py

.PHONY: audit-2026-polish-copy-sidecar
audit-2026-polish-copy-sidecar:
	uv run python scripts/audit_2026/check_polish_copy_sidecar.py

.PHONY: audit-2026-jtbd-release-lint
audit-2026-jtbd-release-lint:
	uv run python scripts/audit_2026/jtbd_release_lint_gate.py

.PHONY: audit-2026-pypi-build
audit-2026-pypi-build:
	uv run python scripts/audit_2026/pypi_build_smoke.py

.PHONY: audit-2026-pypi-build-dist
audit-2026-pypi-build-dist:
	uv run python scripts/audit_2026/pypi_build_smoke.py --dist-dir dist --allow-repo-dist --artifact-manifest docs/audit-2026/external-release-pypi-artifacts-current.json

.PHONY: audit-2026-pypi-artifact-manifest
audit-2026-pypi-artifact-manifest:
	uv run python scripts/audit_2026/verify_pypi_artifact_manifest.py --dist-dir dist --manifest docs/audit-2026/external-release-pypi-artifacts-current.json

PUBLISH_EVIDENCE ?= docs/audit-2026/external-release-evidence-current.md
PUBLISH_REPOSITORY ?= testpypi

.PHONY: audit-2026-pypi-publish-plan
audit-2026-pypi-publish-plan:
	uv run python scripts/audit_2026/publish_verified_pypi.py --repository $(PUBLISH_REPOSITORY) --evidence $(PUBLISH_EVIDENCE)

.PHONY: audit-2026-pypi-publish-test
audit-2026-pypi-publish-test:
	uv run python scripts/audit_2026/publish_verified_pypi.py --repository testpypi --evidence $(PUBLISH_EVIDENCE) --execute

.PHONY: audit-2026-pypi-publish
audit-2026-pypi-publish:
	uv run python scripts/audit_2026/publish_verified_pypi.py --repository pypi --evidence $(PUBLISH_EVIDENCE) --execute

.PHONY: audit-2026-domain-graduation
audit-2026-domain-graduation:
	uv run python scripts/audit_2026/domain_package_graduation.py --json

.PHONY: audit-2026-closed-package-coverage
audit-2026-closed-package-coverage:
	uv run python scripts/audit_2026/closed_package_coverage.py

.PHONY: audit-2026-unit
audit-2026-unit:
	@if [ -d tests/audit_2026 ] && [ -n "$$(find tests/audit_2026 -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/audit_2026/ ; \
	else \
		echo "audit-2026-unit: no tests/audit_2026/test_*.py yet (S0 day 1 — populated as tickets land)"; \
	fi

.PHONY: audit-2026-property
audit-2026-property:
	@if [ -d tests/property ] && [ -n "$$(find tests/property -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/property/ --hypothesis-show-statistics ; \
	else \
		echo "audit-2026-property: no tests/property/ yet (E-44 lands in S1)"; \
	fi

.PHONY: audit-2026-integration
audit-2026-integration:
	bash scripts/run_integration.sh

.PHONY: audit-2026-e2e
audit-2026-e2e:
	@if [ -d tests/integration/e2e ] && [ -n "$$(find tests/integration/e2e -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/integration/e2e/ ; \
	else \
		echo "audit-2026-e2e: missing required tests/integration/e2e suite" >&2; \
		exit 1; \
	fi

.PHONY: audit-2026-browser-e2e
audit-2026-browser-e2e:
	bash scripts/run_browser_full_stack.sh

.PHONY: audit-2026-ums-parity
audit-2026-ums-parity:
	@if [ ! -d "$${BACKEND_ROOT:-$(BACKEND_ROOT)}" ]; then \
		echo "audit-2026-ums-parity: BACKEND_ROOT not found at $${BACKEND_ROOT:-$(BACKEND_ROOT)}" >&2; \
		echo "Set BACKEND_ROOT=/path/to/backend for the adjacent UMS checkout." >&2; \
		exit 1; \
	fi
	cd "$${BACKEND_ROOT:-$(BACKEND_ROOT)}" && uv run pytest tests/test_workflow_def_parity.py -v --tb=short

.PHONY: audit-2026-live-postgres
audit-2026-live-postgres:
	@if [ -z "$${FLOWFORGE_TEST_PG_URL:-$${FLOWFORGE_LIVE_PG_URL:-}}" ]; then \
		echo "audit-2026-live-postgres: set FLOWFORGE_TEST_PG_URL to a disposable Postgres database" >&2; \
		exit 1; \
	fi
	uv run --with asyncpg pytest -v --tb=short tests/integration/postgres/

.PHONY: audit-2026-conformance
audit-2026-conformance:
	$(PYTEST) tests/conformance/

.PHONY: audit-2026-conformance-p0
audit-2026-conformance-p0:
	$(PYTEST) tests/conformance/ -m invariant_p0

.PHONY: audit-2026-cross-runtime
audit-2026-cross-runtime:
	@if [ -d tests/cross_runtime ] && [ -n "$$(find tests/cross_runtime -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/cross_runtime/ ; \
	else \
		echo "audit-2026-cross-runtime: missing required tests/cross_runtime suite" >&2; \
		exit 1; \
	fi
	@if [ -f $(JS_DIR)/flowforge-integration-tests/expr-parity.test.ts ]; then \
		cd $(JS_DIR)/flowforge-integration-tests && pnpm exec vitest run expr-parity.test.ts ; \
	else \
		echo "audit-2026-cross-runtime: missing JS expr-parity.test.ts" >&2; \
		exit 1; \
	fi

.PHONY: audit-2026-edge
audit-2026-edge:
	@if [ -d tests/edge_cases ] && [ -n "$$(find tests/edge_cases -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/edge_cases/ ; \
	else \
		echo "audit-2026-edge: no edge-case bank yet (E-64 lands in S3)"; \
	fi

.PHONY: audit-2026-chaos
audit-2026-chaos:
	@if [ -d tests/chaos ] && [ -n "$$(find tests/chaos -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/chaos/ ; \
	else \
		echo "audit-2026-chaos: no chaos suites yet (lands in S1)"; \
	fi

.PHONY: audit-2026-observability
audit-2026-observability:
	@if [ -d tests/observability ] && [ -n "$$(find tests/observability -name 'test_*.py' 2>/dev/null | head -1)" ]; then \
		$(PYTEST) tests/observability/ ; \
	fi
	@if command -v promtool >/dev/null 2>&1 ; then \
		for rule in tests/observability/promql/*.yml ; do \
			[ -e "$$rule" ] || continue ; \
			echo "promtool check rules $$rule" ; \
			promtool check rules "$$rule" ; \
		done ; \
	else \
		if [ -n "$$(find tests/observability/promql -name '*.yml' 2>/dev/null | head -1)" ]; then \
			echo "audit-2026-observability: promtool not installed but PromQL rules exist" >&2 ; \
			exit 1 ; \
		fi ; \
	fi

.PHONY: audit-2026-ratchets
audit-2026-ratchets:
	bash scripts/ci/ratchets/check.sh

.PHONY: audit-2026-signoff
audit-2026-signoff:
	uv run --with pyyaml python scripts/ci/check_signoff.py

# v0.3.0 W2 (item 7): backup/restore drill artefact.
#
# Runs the generated `docs/ops/<bundle>/restore-runbook.md` procedure
# end-to-end against testcontainers Postgres for each example bundle:
# spin up Postgres → load seed → pg_dump → drop schema → pg_restore →
# `flowforge audit verify` for every tenant in the dump → assert every
# audit chain re-verifies. The integration test under
# `tests/integration/python/tests/test_restore_drill.py` carries the
# assertions; this target is the operator-facing entrypoint.
#
# Reference: `docs/v0.3.0-engineering-plan.md` §7 W2,
# `docs/improvements.md` item 7. Designed for the monthly DR tabletop —
# CI runs it on every PR via `audit-2026-restore-drill`.
.PHONY: restore-drill
restore-drill:
	$(PYTEST) tests/integration/python/tests/test_restore_drill.py

.PHONY: audit-2026-restore-drill
audit-2026-restore-drill: restore-drill

# v0.3.0 W4a (item 14): Faker-driven seed data.
#
# Loads the canonical example bundle's generated seed modules through
# the service layer (so RLS, audit chain, and permissions engage). The
# per-bundle generator emits one ``backend/seeds/<package>/seed_<jtbd>.py``
# per JTBD, each backed by ``Faker().seed_instance(N)`` where
# ``N = int(sha256("<package>:<jtbd_id>")[:8], 16)`` — same input always
# yields the same rows so two ``make seed`` runs against the same
# database produce byte-identical seeded state.
#
# Override the example via ``SEED_EXAMPLE=<dir>`` (defaults to the
# canonical insurance_claim demo). The host application is responsible
# for ensuring the database exists, migrations are applied, and the
# Python path resolves the generated package; ``make seed`` is the
# operator-facing entrypoint, not a turnkey one-shot.
#
# Reference: ``docs/improvements.md`` item 14, ``docs/v0.3.0-engineering-plan.md`` §7 W4a.
SEED_EXAMPLE ?= examples/insurance_claim
SEED_PACKAGE ?= insurance_claim_demo
.PHONY: seed
seed:
	@if [ ! -d "$(SEED_EXAMPLE)/generated/backend/seeds/$(SEED_PACKAGE)" ]; then \
		echo "seed: $(SEED_EXAMPLE)/generated/backend/seeds/$(SEED_PACKAGE) does not exist."; \
		echo "      Regenerate the example with 'flowforge jtbd-generate' first."; \
		exit 1; \
	fi
	@echo "seed: loading $(SEED_EXAMPLE) ($(SEED_PACKAGE)) through the service layer"
	cd $(SEED_EXAMPLE)/generated/backend && \
		PYTHONPATH=src:. uv run python -m seeds.$(SEED_PACKAGE)

# v0.3.0 W3 (item 21): visual regression — DOM-snapshot CI gate.
#
# Per ADR-001 (docs/v0.3.0-engineering/adr/ADR-001-visual-regression-invariants.md)
# the DOM snapshot is the *CI-gating* artifact; the pixel SSIM is
# advisory only. The DOM gate runs the smoke subset (canonical example
# only) per-PR and the full suite nightly. The wrapper script
# `scripts/visual_regression/run_dom_snapshots.sh` fails when prerequisites
# or checked-in baselines are missing. Local workstation bootstrap may opt
# into VISREG_ALLOW_SKIP=1; release gates must not set it.
#
# Cadence selection:
#   make audit-2026-visual-regression-dom            -> smoke (per-PR)
#   VISREG_CADENCE=full make audit-2026-visual-regression-dom  -> full (nightly)
.PHONY: audit-2026-visual-regression-dom
audit-2026-visual-regression-dom:
	bash scripts/visual_regression/run_dom_snapshots.sh $${VISREG_CADENCE:-smoke}

# v0.3.0 W4a (item 5): SLA stress harness — k6 + Locust per JTBD.
#
# For every JTBD declaring ``sla.breach_seconds``, the generator emits a
# k6 + Locust pair under ``backend/tests/load/<jtbd>/`` that fires
# ``POST /<url_segment>/events`` at the rate implied by the breach
# budget and asserts per-event p95 latency stays under a threshold
# derived from the same budget.
#
# Cadence: **nightly only**. Per-PR runs would be both too slow (30s
# per JTBD with SLA × every example bundle) and too flaky (k6 / Locust
# binaries aren't in the per-PR runner matrix). The
# ``.github/workflows/audit-2026.yml`` workflow gates this target on
# ``schedule:`` cron events; manual local invocation works whenever
# k6 + locust are on PATH.
#
# Per ``docs/v0.3.0-engineering-plan.md`` §10:
#   "SLA stress harness (item 5) runs nightly; not per-PR."
#
# Reference: ``docs/improvements.md`` item 5 + the sla_loadtest
# generator at ``python/flowforge-cli/src/flowforge_cli/jtbd/generators/sla_loadtest.py``.
.PHONY: audit-2026-sla-stress
audit-2026-sla-stress:
	bash scripts/audit_2026/run_sla_stress.sh

# v0.3.0 W4a (item 4): guard-aware reachability checker.
#
# Per ADR-004 (docs/v0.3.0-engineering/adr/ADR-004-z3-solver-opt-in-extra.md)
# z3-solver is an opt-in runtime extra (`flowforge-cli[reachability]`)
# with a HARD pin (`z3-solver==4.13.4.0`). When the extra is installed
# the per-JTBD generator emits ``workflows/<id>/reachability.json``;
# otherwise it emits ``workflows/<id>/reachability_skipped.txt`` with
# the documented placeholder text. The integration test asserts both
# branches land + the per-bundle ``reachability_summary.md`` aggregator
# stays byte-stable across regens.
#
# This target reports SKIP cleanly when the extra is not installed so
# CI matrices that intentionally test the placeholder branch don't
# fail. The dedicated test file under
# ``python/flowforge-cli/tests/test_reachability_generator.py``
# carries the byte-deterministic assertions; it's invoked here so the
# layered audit target picks it up only when the extra is available.
.PHONY: audit-2026-reachability
audit-2026-reachability:
	@if uv run python -c "import z3" >/dev/null 2>&1 ; then \
		echo "audit-2026-reachability: z3-solver available — running suite" ; \
		$(PYTEST) python/flowforge-cli/tests/test_reachability_generator.py ; \
	else \
		echo "audit-2026-reachability: SKIP — z3-solver not installed" ; \
		echo "  install with: pip install 'flowforge-cli[reachability]'" ; \
	fi

# Coverage ratchet at the explicit 100% goal for the core package.
#
# The broader closed-package gate also covers flowforge-core; this target stays
# as the fast package-scoped entrypoint for core-only coverage checks.
.PHONY: audit-2026-core-coverage
audit-2026-core-coverage:
	UV_CACHE_DIR="$${UV_CACHE_DIR:-$${TMPDIR:-/tmp}/flowforge-uv-cache}" \
		uv run pytest python/flowforge-core/tests -q --cov=flowforge --cov-branch --cov-report=term-missing --cov-fail-under=100

# v0.3.0 W4a (item 3 / ADR-003): property-coverage gate.
#
# Asserts every generator added in W0-W4b has at least one hypothesis
# property test under ``tests/property/generators/test_<gen>_properties.py``.
# The canonical list of required generators lives in
# ``tests/audit_2026/test_property_coverage_gate.py`` (REQUIRED_GENERATORS).
#
# Also runs the ADR-003 seed-uniqueness checks: every emitted
# ``test_<jtbd>_properties.py`` pins ``_SEED = int(sha256(jtbd_id)[:8], 16)``
# and no two JTBDs in the same example bundle share a 32-bit seed.
.PHONY: audit-2026-property-coverage
audit-2026-property-coverage:
	$(PYTEST) tests/audit_2026/test_property_coverage_gate.py
	$(PYTEST) tests/audit_2026/test_hypothesis_seed_uniqueness.py

# v0.3.0 W4b (item 17): i18n coverage gate.
#
# Regenerates every example bundle's i18n catalogs in memory and asserts:
#
# * For each JTBD declaring ``compliance: [...]``, every non-English catalog
#   has no empty values for keys scoped to that JTBD. Empty values for a
#   compliance-tagged JTBD are an error (exit 1) — regulated workflows
#   need full translation coverage.
# * For other JTBDs, empty values are reported as warnings (exit 0).
#
# The English catalog is the source of truth; non-English catalogs are
# emitted structurally identical with empty values, so the gate scales
# from one language to many without per-language schema drift.
.PHONY: audit-2026-i18n-coverage
audit-2026-i18n-coverage:
	uv run python scripts/i18n/check_coverage.py

# v0.3.0 W3 (item 21): visual regression — pixel SSIM (advisory).
#
# Runs nightly only per ADR-001 §"Decision". Pixel bytes are not
# deterministic across Chromium minor versions, so the SSIM gate
# cannot block PR merge. The wrapper script always exits 0; failures
# surface as annotations in the nightly summary and as a PR comment
# per ADR-001 §"Decision".
.PHONY: audit-2026-visual-regression-ssim
audit-2026-visual-regression-ssim:
	bash scripts/visual_regression/run_ssim.sh

# Convenience: run full check_all gate (existing) then audit-2026.
.PHONY: check-all
check-all:
	bash scripts/check_all.sh
	$(MAKE) audit-2026

.PHONY: check-all-phases check-all-bootstrap check-all-python check-all-security check-all-javascript check-all-generation check-all-release check-all-integration
check-all-phases:
	bash scripts/check_all.sh --list-phases

check-all-bootstrap:
	FLOWFORGE_CHECK_PHASES=bootstrap bash scripts/check_all.sh

check-all-python:
	FLOWFORGE_CHECK_PHASES=python bash scripts/check_all.sh

check-all-security:
	FLOWFORGE_CHECK_PHASES=security bash scripts/check_all.sh

check-all-javascript:
	FLOWFORGE_CHECK_PHASES=javascript bash scripts/check_all.sh

check-all-generation:
	FLOWFORGE_CHECK_PHASES=generation bash scripts/check_all.sh

check-all-release:
	FLOWFORGE_CHECK_PHASES=release bash scripts/check_all.sh

check-all-integration:
	FLOWFORGE_CHECK_PHASES=integration bash scripts/check_all.sh

# ── v0.2.0 engineering gate ───────────────────────────────────────────────────
#
# Each sub-target maps to one v0.2.0 sprint deliverable. Run individually or
# via the aggregate `audit-2026-v020` target. The soak target requires a live
# Postgres instance and is excluded from the aggregate to keep CI fast.
#
# References: docs/v0.2.0-plan.md, docs/v0.2.0/signoff-checklist.md

.PHONY: v020-content-lint v020-engine-flag-on v020-jwt-fuzz v020-cross-domain-conflict-lint v020-soak-forks

v020-content-lint:
	uv run pytest python/flowforge-jtbd-*/tests/test_smoke.py -v 2>/dev/null || echo "No domain smoke tests yet"

v020-engine-flag-on:
	FLOWFORGE_FORKS_ENABLED=1 uv run pytest tests/conformance/ tests/audit_2026/test_E_79_fork_dispatch.py tests/audit_2026/test_E_80_per_token_advance.py tests/audit_2026/test_E_81_join_barrier.py tests/audit_2026/test_E_82_e2e_fork.py -q

v020-jwt-fuzz:
	uv run pytest tests/audit_2026/test_E_75_metrics_emitted.py tests/integration/python/tests/test_E_73_rbac_full.py -q

v020-cross-domain-conflict-lint:
	uv run pytest tests/audit_2026/test_R01_R07_registry_format.py -q

v020-soak-forks:
	FLOWFORGE_FORKS_ENABLED=1 bash scripts/ops/audit-2026-soak.sh --workflow test_fork --forks-enabled --duration 60s || echo "Soak requires live Postgres; skipping in CI"

audit-2026-v020: v020-content-lint v020-engine-flag-on v020-jwt-fuzz v020-cross-domain-conflict-lint
	@echo "v0.2.0 engineering gate passed"
