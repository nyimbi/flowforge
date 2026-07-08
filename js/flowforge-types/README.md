# @flowforge/types

Flowforge JS package. See `docs/workflow-framework-portability.md` §3.2 for scope.

Schema-derived types in `src/form_spec.ts`, `src/workflow_def.ts`, and
`src/jtbd.ts` are generated from the Python JSON schemas:

```bash
pnpm --filter @flowforge/types gen
pnpm --filter @flowforge/types gen:check
```

The main `scripts/check_all.sh` gate runs `pnpm types:check`, so Python schema
changes must include regenerated TypeScript outputs in the same change.
