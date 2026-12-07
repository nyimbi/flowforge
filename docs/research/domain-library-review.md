# FlowForge business-process libraries and templates: review

Date: 2026-12-07. Scope: all `python/flowforge-jtbd-*` packages, the
`flowforge_jtbd` template library, and the domain prompt/citation kit. This
is a read-only review; no library data was changed.

## How the pieces are meant to be consumed

There are three distinct artefact families, and they are **not** governed by
one schema:

| Family | Consumer | Model / validator |
|---|---|---|
| `jtbds/*.yaml` descriptors | authoring / reference | prose-shaped YAML with `stages`, `documents_required`, `approvals` |
| `examples/bundle.json` | `flowforge jtbd lint`, `flowforge jtbd-generate` | `flowforge_jtbd.spec` (lint, `extra=allow`) and `jtbd-1.0.schema.json` (generate, strict) |
| `templates/library/*.json` | `TemplateCache.instantiate` | canonical `WorkflowDef` |

This matters: validating a descriptor against the strict canonical
`flowforge_jtbd.dsl.spec.JtbdSpec` is a category error. The strict model is
the generator/storage contract; the descriptors are authored against a
looser, forward-evolving shape. The findings below use each family's real
consumer.

## Inventory

| Artefact | Count |
|---|---:|
| Domain packages (excluding `flowforge-jtbd-hub`) | 30 |
| Distributions shipping | 5 (`banking`, `gov`, `healthcare`, `hr`, `insurance`) |
| Distributions marked `-starter` | 25 |
| Individual JTBD YAML descriptors | 156 |
| Example bundles (`examples/bundle.json`) | 30 |
| Reusable workflow templates (`templates/library/*.json`) | 12 |
| i18n catalogs (all `en`) | 30 |
| Author prompt domains (`team-prompts/*/author.md`) | 3 + template |
| Citation files (`team-prompts/*/citations.yaml`) | 3 + template |

## Strengths

- Every one of the 30 domain packages has real JTBD descriptors, an example
  bundle, roles, permissions, i18n and a smoke test. No package is empty.
- All **12 of 12** reusable workflow templates instantiate to a canonical,
  valid `WorkflowDef` when their required parameters are supplied. This is
  the healthiest asset in the library and is directly usable today.
- Package layout is uniform: `domain.yaml`, `roles.yaml`,
  `permissions.yaml`, `jtbds/*.yaml`, `examples/bundle.{yaml,json}`,
  `i18n/en.json`, plus a smoke test.
- Domain metadata is rich: 25 distinct `team_id` values, and
  `reviewer_credentials` lists in 21 of 30 packages.

## Findings

### P0 - No example bundle can be generated

Reproduction:

```bash
uv run flowforge jtbd-generate \
  --jtbd python/flowforge-jtbd-insurance/src/flowforge_jtbd_insurance/examples/bundle.json \
  --out /tmp/out
```

Result: **0 of 30** bundles generate any file. `parse_bundle()` validates
against `jtbd-1.0.schema.json` and rejects:

- custom `compliance` values (28 of 30 bundles), e.g. `GAAP_ASC_944`,
  `NAIC_SSAP_55`, `state_DOI_regulations`, `consumer_protection`;
- custom `data_sensitivity` values (28 of 30), e.g. `financial`,
  `confidential_business`, `regulatory`;
- custom `notifications[].trigger` values (9 of 30), e.g.
  `recovery_received`;
- `data_capture` fields of PII-bearing kinds with no `pii` flag (24 of 30).

Root cause is a contract mismatch inside the framework, not a typo in the
data. `flowforge_jtbd.dsl.spec` deliberately types `NotificationTrigger`
as open `str` and documents that jurisdiction-specific compliance regimes
and custom sensitivity tags are expected. `jtbd-1.0.schema.json` closes
those same fields to fixed enums. The two contracts disagree, so every
domain bundle - which is exactly where domain-specific values arise - fails
at the strict boundary.

### P0 - Every example bundle fails lint

Running `flowforge jtbd lint` on all 30 bundles gives **0 passing**,
with 2120 `error` findings, 424 `info`, and 87 `warning`.

- `missing_required_stage`: 2120. `bundle.json` entries omit `stages`
  entirely, even though the matching `jtbds/*.yaml` descriptors do declare
  stages. The lint model defaults `stages` to empty, so all five required
  stages are reported missing on every JTBD.
- `actor_role_undeclared`: 87 warnings - bundle actors reference roles not
  present in `shared_roles`.
- `optional_stage_recommended`: 424 info.

So the lint-facing model *can* read these bundles (my earlier "0 of 156
valid" claim used the wrong model and is withdrawn), but the library does
not pass its own linter.

### P1 - Shipping metadata is internally inconsistent

- The 5 shipping distributions still declare `package = false` and version
  `0.0.1`, while the release policy requires `package = true` at `0.5.x`
  for shipping packages.
- `docs/research/domain-graduation/*.md` labels those five `shipping` while
  recording `package: false` and `version: 0.0.1` in the same file.
- `gov`, `healthcare` and `insurance` are tier-A packages with **zero**
  `reviewer_credentials`, so the E-48b SME gate is not evidenced. In total
  9 of 30 packages have no reviewer credentials.

Resolving these needs a named reviewer decision; I have not changed them.

### P2 - Thin automated assurance

- Each package's smoke test asserts only key presence and non-empty
  `data_capture`. Nothing in CI validates a bundle with `parse_bundle()` or
  lints it, so both P0 defects above are invisible to `check_all.sh`.
- 130 of 156 descriptors carry neither `compliance` nor
  `data_sensitivity`; 10 `data_capture` fields omit the required `pii`.
- The author prompt and citation kit covers only banking, healthcare and
  insurance. The other 27 domains have none.
- All 30 i18n catalogs are English-only although 25 bundles declare
  multiple `languages`.

## Recommended remediation (in order)

1. Reconcile the schema contract. Either make `jtbd-1.0.schema.json` accept
   open `compliance`, `data_sensitivity` and `trigger` strings (matching
   `dsl/spec.py`), or tighten `dsl/spec.py` and document an explicit
   `regimes` sidecar. Do not silently drop the domain values.
2. Build the example bundles from the descriptors so `stages` is present, or
   make the linter read stages from the sibling descriptors. Re-lint until
   all 30 bundles pass.
3. Add a CI gate that runs `parse_bundle()` and `flowforge jtbd lint` over
   every `examples/bundle.json`, failing on drift with a signed baseline
   for intentionally legacy artefacts.
4. Resolve the five shipping packages: either `package = true` at `0.5.0`
   with named E-48b signoff, or relabel them staged and remove them from
   release metadata. Add tier-A reviewer credentials for `gov`,
   `healthcare` and `insurance`.
5. Backfill `pii`, `compliance` and `data_sensitivity` on the 130/10 gaps,
   extend the prompt/citation kit to all 30 domains, and generate the
   declared non-English i18n catalogs.

## Evidence sources

- `python/flowforge-jtbd-*/src/*/{domain.yaml,jtbds,examples,i18n}`
- `python/flowforge-jtbd/src/flowforge_jtbd/templates/library/`
- `python/flowforge-jtbd/team-prompts/`
- `python/flowforge-cli/src/flowforge_cli/jtbd/parse.py`
- `python/flowforge-jtbd/src/flowforge_jtbd/{spec.py,dsl/spec.py,lint/lifecycle.py}`
- `python/flowforge-core/src/flowforge/dsl/schema/jtbd-1.0.schema.json`
- `docs/research/domain-graduation/`

## Remediation status (2026-12-07, same session)

The user confirmed these bundles are meant to be baseline workflows, so
the P0 findings were fixed rather than documented as blockers:

- Added `flowforge_jtbd.dsl.migrate` and
  `scripts/migrate_domain_libraries.py`; migrated all 156 descriptors and
  30 bundles to the canonical spec. Domain detail is preserved under
  `annotations`.
- Aligned `jtbd-1.0.schema.json` with `dsl/spec.py`: notification
  `channel` now accepts `mail` and `push`, and `trigger` is an open
  domain-specific string.
- Regenerated `bundle.yaml` from the canonical `bundle.json` so
  `load_bundle()` returns real workflows instead of an id-only manifest.
- Taught the lint adapter to read authored stages from
  `annotations.stages`.
- Added `python/flowforge-jtbd/tests/test_domain_libraries.py` as a CI
  gate over every descriptor, bundle and manifest.

Verified after migration: 156/156 descriptors canonical, 30/30 bundles
canonical and schema-valid, 30/30 bundles generate files, 30/30 bundles
lint clean (0 errors, 0 warnings, 424 advisory info findings). See
`docs/jtbd-domain-libraries.md`.

Still needing a named human decision: the five shipping distributions'
`package`/version metadata and the missing tier-A reviewer credentials
for `gov`, `healthcare` and `insurance`.
