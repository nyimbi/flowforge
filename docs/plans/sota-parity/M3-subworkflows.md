# M3: Sub-workflows

Status: not started. Depends on: M0 (DSL fields), M1 (`subworkflow_timeout` timer kind). Blocks: M4 (designer node), M5 (tree view).

Decision IDs (W-xx) are in `decisions.md`.

## Goal

A parent workflow can start a child workflow and wait for it. The link between them is stored, the child is pinned to a version, data moves through explicit mappings, a failing child reaches the parent, and the parent decides what happens to a running child when it leaves the state.

## What already exists (verified)

- `_enter_subworkflow` in `python/flowforge-core/src/flowforge/engine/fire.py` (line 1255). It writes `instance.context[SUBWORKFLOW_KEY] = {"key", "state", "status": "running"}`, appends to `history`, and emits `OutboxEnvelope(kind="wf.subworkflow.start", body={"parent_instance_id", "parent_def_key", "subworkflow_key", "return_state"}, correlation_id=instance.id)`.
- `SUBWORKFLOW_COMPLETE_EVENT = "subworkflow_complete"` (fire.py line 1163). The host fires it on the parent.
- `python/flowforge-core/src/flowforge/engine/subworkflow.py` documents the host-driven contract.
- No child storage. No input or output mapping. No depth limit. No close policy. No version pin.
- `State.subworkflow_key` exists (`dsl/workflow_def.py` line 157).

Engine behaviour that must not change: the envelope kind `wf.subworkflow.start` and its existing body keys keep their names. New keys are added, never renamed.

## Files

Core (pure):
- `python/flowforge-core/src/flowforge/engine/subworkflow_mapping.py` (new): dot-path resolution and mapping application.
- `python/flowforge-core/src/flowforge/engine/fire.py`: extend `_enter_subworkflow`; add close-envelope emission.

Adapter (I/O):
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/subworkflow_links.py` (new): `SqlAlchemySubworkflowLinks` and the handlers.
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/alembic_bundle/versions/r5_subworkflow_links.py` (new; check the number is free with `ls`).

API:
- `python/flowforge-fastapi/src/flowforge_fastapi/tree_router.py` (new): `GET /instances/{id}/children`.

## Work units

### U3-1. DSL fields and validation

File `python/flowforge-core/src/flowforge/dsl/workflow_def.py`. Add to `State` (decision W-03, W-05, W-08):

```python
subworkflow_input: dict[str, str] = PField(default_factory=dict)
subworkflow_output: dict[str, str] = PField(default_factory=dict)
subworkflow_close: Literal["terminate", "abandon", "request_cancel"] = "request_cancel"
subworkflow_timeout_seconds: int | None = PField(default=None, ge=1)
```

Add a `State` model validator:
- Every value in `subworkflow_input` and `subworkflow_output` must match `^context(\.[A-Za-z_][A-Za-z0-9_]*)+$` for input values, and `^[A-Za-z_][A-Za-z0-9_]*$` for output keys. Otherwise `ValueError("invalid mapping path: <path>")`.
- Each non-empty mapping, input or output, is allowed only when `kind == "subworkflow"`. Otherwise `ValueError("subworkflow mapping on non-subworkflow state: <name>")`.
- `subworkflow_key` is required when `kind == "subworkflow"`.

Output mapping key syntax: the parent key is the dict key and the child path is the value. Example: `{"approved_amount": "context.result.amount"}` copies the child's `context.result.amount` into the parent's `context.approved_amount`.

Schema: update `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json` by hand (G-10). Run `python/flowforge-core/tests/unit/test_dsl_schema_sync.py`.

Tests `python/flowforge-core/tests/unit/test_dsl_subworkflow.py`:

| name | input | expected |
|---|---|---|
| `valid_mapping_loads` | input `{"amount": "context.claim.amount"}` on a subworkflow state | loads |
| `bad_path_rejected` | input `{"x": "claim.amount"}` (no `context.` prefix) | ValidationError `invalid mapping path` |
| `mapping_on_task_rejected` | input set on a `manual_review` state | ValidationError `non-subworkflow state` |
| `subworkflow_needs_key` | kind `subworkflow`, no key | ValidationError |
| `close_default` | none set | `subworkflow_close == "request_cancel"` |

Commit: `feat(core): subworkflow mapping, close policy, and timeout fields`

### U3-2. Mapping (pure)

File `python/flowforge-core/src/flowforge/engine/subworkflow_mapping.py`.

```python
class MappingError(ValueError): ...

def resolve_path(root: dict[str, Any], dotted: str) -> Any:
    """`dotted` starts with `context.`; the first segment is dropped and the rest walks `root`.
    Raises MappingError(f"missing path: {dotted}") when a segment is absent."""

def apply_input(parent_context: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Child context: {child_key: resolve_path(parent_context_wrapped, path)}. A missing path raises MappingError."""

def apply_output(child_context: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Parent values to write back: {parent_key: resolve_path(child_wrapped, path)}."""
```

`parent_context_wrapped` is `{"context": parent_context}`. The same wrapping applies to the child. Keep the `context.` prefix on input paths so one resolver serves both.

Tests `python/flowforge-core/tests/unit/test_subworkflow_mapping.py`:
- `resolves_nested`: `{"context": {"a": {"b": 3}}}`, path `context.a.b` gives 3.
- `missing_segment`: path `context.a.zz` raises `MappingError("missing path: context.a.zz")`.
- `input_copies_values`: input mapping `{"amount": "context.claim.amount"}` with parent `{"claim": {"amount": 500}}` gives `{"amount": 500}`.
- `output_writes_back`: child `{"result": {"amount": 450}}`, output `{"approved": "context.result.amount"}` gives `{"approved": 450}`.
- `values_are_copied_not_shared`: mutate the returned dict; the parent context is unchanged. Use `copy.deepcopy`.

Commit: `feat(core): subworkflow input and output mapping`

### U3-3. Engine: spawn envelope carries everything the handler needs

Edit `_enter_subworkflow` in `fire.py`. The envelope body gains these keys. Existing keys stay as they are.

| key | value | source |
|---|---|---|
| `input` | `apply_input(instance.context, state_def.subworkflow_input)` | U3-2 |
| `depth` | `parent_depth + 1` where `parent_depth = instance.context.get("__subworkflow_depth__", 0)` | context |
| `parent_state` | `state_def.name` (the existing `return_state` is the same value; keep both) | state |
| `principal_id` | the `FireRequest.principal.user_id` if present, else `None` | fire kwargs |
| `timeout_seconds` | `state_def.subworkflow_timeout_seconds` | state |

`dedupe_key = f"sub:start:{instance.id}:{instance.seq}:{state_def.name}"`. Set it on the envelope (G-05).

If `depth + 1 > 5`, do not emit `wf.subworkflow.start`. Instead emit a transition-less failure: put `{"reason": "depth_exceeded"}` in `instance.context[SUBWORKFLOW_KEY]["failure"]` and emit `wf.subworkflow.fail_local` with body `{"parent_instance_id", "parent_state", "reason": "depth_exceeded"}`. The handler fires `subworkflow_failed` on the parent (W-07). The check happens in the engine so no child row is created.

Also when a fire leaves a `subworkflow` state, emit `wf.subworkflow.close` with body `{"parent_instance_id", "parent_state", "policy": state_def.subworkflow_close}` and `dedupe_key = f"sub:close:{instance.id}:{instance.seq}:{state_def.name}"`. Emit only when the link is still `running`; the engine cannot see that, so the handler checks (U3-4) and ignores a close for a link that is already closed.

Tests `python/flowforge-core/tests/unit/test_fire_subworkflow_envelopes.py`:
1. `spawn_carries_input`: parent context `{"claim": {"amount": 500}}`, input mapping on the state. The envelope body `input == {"amount": 500}`.
2. `depth_increments`: parent context `{"__subworkflow_depth__": 2}`. Body `depth == 3`.
3. `depth_limit_refuses_spawn`: parent depth 5. No `wf.subworkflow.start`; one `wf.subworkflow.fail_local` with `reason == "depth_exceeded"`.
4. `leaving_emits_close`: fire the event that leaves the subworkflow state. One `wf.subworkflow.close` with the configured policy.
5. `keys_unchanged`: the four existing body keys have the same values as before this change.

Commit: `feat(core): subworkflow spawn carries input, depth, and close policy`

### U3-4. Link table

Revision `r5_subworkflow_links.py`. Table `workflow_instance_links` (decision W-02):

| column | type | constraint |
|---|---|---|
| `id` | String(36) | primary key (UUID7) |
| `tenant_id` | String(64) | not null, indexed |
| `parent_instance_id` | String(36) | not null, indexed |
| `child_instance_id` | String(36) | not null, unique |
| `parent_state` | String(128) | not null |
| `child_def_key` | String(255) | not null |
| `child_def_version` | String(64) | not null (pinned) |
| `status` | String(16) | not null, CHECK in (`running`,`completed`,`failed`,`cancelled`,`timed_out`) |
| `close_policy` | String(16) | not null |
| `depth` | Integer | not null |
| `principal_id` | String(128) | null |
| `result` | JsonB | null |
| `created_at` | timestamptz | not null |
| `closed_at` | timestamptz | null |

Unique `(parent_instance_id, parent_state)` where `status = 'running'` (partial unique index). That gives one running child per parent state.

Downgrade drops the table.

Test `python/flowforge-sqlalchemy/tests/test_alembic_r5.py`: upgrade and downgrade round trip; a second running child for the same parent state is rejected.

Commit: `feat(sqlalchemy): subworkflow link table with one running child per state`

### U3-5. Handlers

File `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/subworkflow_links.py`.

```python
async def handle_subworkflow_start(envelope: OutboxEnvelope, *, instances: InstanceStore, definitions: DefinitionSource, links: SqlAlchemySubworkflowLinks, now: datetime) -> None: ...
async def handle_subworkflow_fail_local(envelope, *, instances: InstanceStore, now: datetime) -> None: ...
async def handle_subworkflow_close(envelope, *, instances: InstanceStore, links: SqlAlchemySubworkflowLinks, now: datetime) -> None: ...
async def on_child_terminal(child: Instance, *, instances, links, definitions, now) -> None: ...
```

`DefinitionSource` is the host's definition lookup. Read `flowforge_fastapi/registry.py` for the existing lookup used by `router_runtime.py`, and reuse that type. Do not add a second lookup.

`handle_subworkflow_start`, in order:
1. If a link exists for `(parent_instance_id, parent_state)` with status `running`, return (idempotent).
2. Load the child definition: `definitions.latest(child_def_key)`. Pin `child_def_version = wd.version`.
3. `child_id = new_id()` (uuid6, G-06).
4. `child = new_instance(wd, instance_id=child_id, initial_context={**apply_input_result, "__subworkflow_depth__": depth, "__parent_instance_id__": parent_id})` where the input result is `body["input"]`.
5. `await instances.create_instance(child, workflow_def=wd, tenant_id=tenant_id)`.
6. Insert the link row with status `running`.
7. Write audit `subworkflow.started`.

`on_child_terminal(child)` runs when the child reaches `terminal_success` or `terminal_fail`. The host calls it from the same place that publishes `instance.state_changed`.
1. Find the link by `child_instance_id`. If none, return.
2. If `child.state` is `terminal_success`: `output = apply_output(child.context, parent_state.subworkflow_output)`, status `completed`, event `subworkflow_complete`.
3. If `terminal_fail`: status `failed`, event `subworkflow_failed`, payload `{"child_instance_id", "reason"}`.
4. Set `closed_at = now`, `result = payload`.
5. Load the parent with `instances.get_for_tenant(parent_id, tenant_id=...)`, fire the event with `fire_request(wd, parent, FireRequest(event=..., tenant_id=..., idempotency_key=f"sub:done:{link_id}", payload=...))`, then `instances.put(parent, tenant_id=...)`.
6. If the parent is no longer in `parent_state` (it left by timeout or cancel), the fire is refused by the engine. Catch `FireBlocked` and record the link as closed, with audit `subworkflow.late_completion`.

`handle_subworkflow_close`:
- Look up the running link for `(parent_instance_id, parent_state)`. If none, return (the child already closed).
- `terminate`: set the child `cancelled`, reason `parent_closed`, `put`. Link `cancelled`.
- `request_cancel`: fire `parent_cancelled` on the child with `idempotency_key=f"sub:cancel:{link_id}"`. The child decides. Link stays `running` until its terminal state arrives.
- `abandon`: link `cancelled`, `closed_at = now`, audit `subworkflow.abandoned`. The child keeps running with no parent link. Its terminal state does not fire anything on the parent.

Timeout (W-08): M1 `subworkflow_timeout` timer. On fire of `subworkflow_timeout`, if the link is `running`, apply the close policy as above, set link `timed_out`, and fire `subworkflow_timeout` on the parent. The fire is an M1 timer handler, not a new handler.

Tests `python/flowforge-sqlalchemy/tests/test_subworkflow_links.py` (real Postgres, scratch database; child and parent are real definitions loaded from `examples/` or from fixture files under `python/flowforge-sqlalchemy/tests/fixtures/subworkflow/`):
1. `start_pins_version`: publish parent with child v1; start; publish child v2; the link keeps `child_def_version` of v1.
2. `start_is_idempotent`: run the handler twice. One child, one link.
3. `child_success_fires_complete`: child reaches terminal_success. Parent state moves on the `subworkflow_complete` transition. Output mapping values are present in the parent context.
4. `child_failure_fires_failed`: terminal_fail. Parent takes the `subworkflow_failed` transition.
5. `terminate_cancels_child`: parent leaves the state while the child runs under `terminate`. Child `cancelled` with reason `parent_closed`.
6. `request_cancel_fires_on_child`: the child's `parent_cancelled` transition is taken.
7. `abandon_leaves_child_running`: child status unchanged. A later child completion fires nothing on the parent.
8. `late_completion_recorded`: parent has already timed out. Child completes. Audit `subworkflow.late_completion`, parent unchanged.
9. `depth_five_chain`: a chain of 5 children starts. The sixth spawn does not create a row and the parent fires `subworkflow_failed` with reason `depth_exceeded`.

Commit per sub-step: `feat(sqlalchemy): subworkflow start and terminal handlers`, then `feat(sqlalchemy): close policies and late-completion handling`.

### U3-6. Tree API

File `python/flowforge-fastapi/src/flowforge_fastapi/tree_router.py`.

`GET /instances/{instance_id}/children?depth=1..5` (decision W-10). Default depth 1. Requires `workflow.overview.read`. Response:

```json
{"instance_id": "...", "def_key": "...", "state": "...", "status": "running",
 "children": [{"instance_id": "...", "def_key": "...", "state": "...", "status": "...", "children": []}]}
```

Implement as a recursive CTE over `workflow_instance_links`, bounded by `depth` in SQL. Do not recurse in Python.

Tests `python/flowforge-fastapi/tests/test_tree_router.py`:
- `depth_one_lists_direct_children_only`.
- `depth_bound_enforced`: `depth=6` gives 422.
- `tenant_isolation`: a child in another tenant is not returned.

Commit: `feat(fastapi): subworkflow tree endpoint`

### U3-7. Timeout wiring

Register `subworkflow_timeout` as a timer kind in M1's `workflow_timers` usage (the `kind` column already allows it per S-11). When entering a `subworkflow` state with `subworkflow_timeout_seconds`, the engine emits `wf.timer.armed` with `timer_kind="subworkflow_timeout"` and `event="subworkflow_timeout"` (M1 U1-6 helper).

Test: `timeout_arms_timer`: entering the state emits an arm envelope with `timer_kind == "subworkflow_timeout"` and `due_at = now + timeout`.

Commit: `feat(core): subworkflow timeout timer`

## Flag

`subworkflows.enabled` (W-12, default true). Turning it off refuses new spawns with a `subworkflow_failed` reason `disabled`, so existing links can finish.

## Acceptance criteria

- All named tests pass. Canary: the `depth_five_chain` test with the depth check removed in a scratch copy fails (depth six creates a row). Record the output.
- `uv run pytest python/flowforge-core/tests -q`, `python/flowforge-sqlalchemy/tests`, `python/flowforge-fastapi/tests` pass.
- Ratchets pass. SQL uses bound parameters only.
- `make audit-2026-conformance-p0` passes.
- Parent and child stay in one tenant. The test `tenant_isolation` covers spawn, which must refuse a child definition from another tenant.
- docs-qa clean. `docs/subworkflows.md` written: spawn, mapping, close policies, failure, depth, timeout, tree endpoint.
- Example: `examples/claim-with-appraisal/` with a parent and child definition.

## Commit order

1. `feat(core): subworkflow mapping, close policy, and timeout fields` (U3-1)
2. `feat(core): subworkflow input and output mapping` (U3-2)
3. `feat(core): subworkflow spawn carries input, depth, and close policy` (U3-3)
4. `feat(sqlalchemy): subworkflow link table with one running child per state` (U3-4)
5. `feat(sqlalchemy): subworkflow start and terminal handlers` (U3-5a)
6. `feat(sqlalchemy): close policies and late-completion handling` (U3-5b)
7. `feat(fastapi): subworkflow tree endpoint` (U3-6)
8. `feat(core): subworkflow timeout timer` (U3-7)
9. `docs(subworkflows): spawn, mapping, and close reference, with example`

Push after each commit. No AI attribution lines.

## Not in scope

- Map-of-children (W-01). A `parallel_map` over subworkflows is a follow-on plan.
- Automatic compensation across the parent and child (W-06). Compensation runs only when a transition declares its effects.
