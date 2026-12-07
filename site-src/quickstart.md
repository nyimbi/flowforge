# Quickstart

Get a generated application running from a checkout in a few minutes.

## Prerequisites

Python 3.11+, `uv`, Node 22, and `pnpm` 11.1.3. The JS toolchain is only
needed for the designer and the full gate; the CLI works without it.

```bash
make setup
```

Use `FLOWFORGE_SKIP_JS=1 bash scripts/setup.sh` if you only need Python.

## Take the guided tour

```bash
uv run flowforge tutorial --out /tmp/flowforge-demo --no-pause
```

The tutorial writes a small project and explains each step as it goes. Add
`--domain <name>` to load one of the installed domain bundles instead.

## Generate an application

```bash
uv run flowforge jtbd-generate \
  --jtbd examples/insurance_claim/jtbd-bundle.json \
  --out /tmp/flowforge-insurance \
  --force
```

The output contains workflow definitions, form specs, backend models and
routers, React steps, tests, design tokens, i18n catalogs, and an operator
runbook. See [application generation](../docs/jtbd-generation.md) for the full
file inventory.

## Validate and simulate

```bash
uv run flowforge validate \
  --def /tmp/flowforge-insurance/workflows/claim_intake/definition.json

uv run flowforge simulate \
  --def /tmp/flowforge-insurance/workflows/claim_intake/definition.json \
  --events submit
```

`validate` runs the JSON schema check first, then compiler checks for
topology, priorities, and engine support. `simulate` walks events through the
same engine used in production, without I/O.

## Inspect the workflow

Edit the generated definition in the visual editor, or read the
[workflow DSL reference](../docs/workflow-dsl-reference.md) to add states,
guards, gates, and effects by hand. Regeneration is byte-identical, so any
manual change is a deliberate edit rather than drift.

## Check the workspace

```bash
bash scripts/check_all.sh
make audit-2026
```

These are the two gates CI treats as binding. See the CLI's live help with
`uv run flowforge --help`, and run `uv run flowforge doctor` if the local
environment is misconfigured.
