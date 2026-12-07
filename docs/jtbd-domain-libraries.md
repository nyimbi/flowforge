# JTBD domain libraries as baseline workflows

The `python/flowforge-jtbd-*` packages are **baseline workflows for a
domain**, not prose fixtures. Each shipping package contains a canonical
`examples/bundle.json` (and an identical `examples/bundle.yaml` manifest)
that can be linted, generated, published and installed like any other
JTBD bundle.

## Current contract

| Artefact | Required form |
|---|---|
| `jtbds/*.yaml` | canonical `JtbdSpec` |
| `examples/bundle.json` | canonical `JtbdBundle`, also valid against `jtbd-1.0.schema.json` |
| `examples/bundle.yaml` | same canonical bundle as JSON, for `load_bundle()` |
| `templates/library/*.json` | `TemplateCache` template instantiating to canonical `WorkflowDef` |

The old authoring shape (top-level `stages`, `domain`, `signoff`,
`documents_required[].description`, `approvals[].when`,
`notifications[].channel` values such as `certified_mail`, and
jurisdiction-specific `compliance` strings) is gone. No compatibility
shim accepts it.

## Migration

`flowforge_jtbd.dsl.migrate` maps authored documents forward:

- `migrate_jtbd()` / `migrate_bundle()` produce canonical dicts.
- Domain detail that has no canonical home is preserved under
  `annotations`: authored lifecycle stages, original compliance regimes,
  sensitivity tags, notification channels, document retention text,
  approval `when`/`rationale`, SLA targets and legacy top-level keys.
- IDs are normalised to lowercase snake_case and `requires` /
  `handled_by` references are remapped in the same pass.
- Legacy field kinds (`url`, `identifier`, `bool`, `code`, `integer`,
  `list`) map to canonical kinds and the original is kept in
  `annotations.field_kind_detail`.
- Unknown compliance regimes are bucketed into the eight canonical
  governance tags; the exact source string is kept in
  `annotations.compliance_detail`.
- Every role used as an actor or approver is added to `shared.roles` so
  the bundles lint without `actor_role_undeclared` warnings.

Apply the migration with:

```bash
uv run python scripts/migrate_domain_libraries.py
uv run python scripts/migrate_domain_libraries.py --check   # fails on drift
```

The migration is idempotent. `--check` is the CI gate and is also
covered by `python/flowforge-jtbd/tests/test_domain_libraries.py`, which
validates all descriptors, bundles and manifests against the canonical
models and the JSON schema.

## Lint lifecycle stages

Canonical `JtbdSpec` deliberately has no `stages` field. The authored
lifecycle is preserved at `annotations.stages`, and the CLI lint adapter
lifts it into the lint-facing `JtbdLintSpec` shape. Stage-completeness
rules therefore still evaluate the author's declared lifecycle without
widening the canonical spec.

## Using a baseline

```bash
uv run flowforge jtbd lint python/flowforge-jtbd-insurance/src/flowforge_jtbd_insurance/examples/bundle.json
uv run flowforge jtbd-generate --jtbd python/flowforge-jtbd-insurance/src/flowforge_jtbd_insurance/examples/bundle.json --out generated
```

All 30 domain bundles currently lint clean (only advisory
`optional_stage_recommended` info) and generate files.
