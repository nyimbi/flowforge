# M4: Visual modeller

Status: not started. Depends on: M0 (adapter), M1 to M3 (node kinds and fields). Blocks: nothing in this plan.

Decision IDs (M-xx, A-xx) are in `decisions.md`.

## Goal

A process designer can build, edit, and check a workflow with a mouse or a keyboard. Every drag action has a keyboard path (WCAG 2.2 SC 2.5.7 and 2.1.1). Designs import and export as a documented BPMN 2.0 subset, and anything outside that subset is reported, never dropped silently.

## Existing code (verified)

| Symbol | File | State |
|---|---|---|
| `WorkflowStateKind` (9 members) | `js/flowforge-designer/src/types.ts` line 18 | adds `parallel_map` and `hibernate` in U4-1 |
| `Designer` component | `js/flowforge-designer/src/Designer.tsx` | keeps; gains palette, splice, keyboard |
| `layoutFlowchart`, `flowchartShape` | `js/flowforge-designer/src/flowchart.ts` | reused for Tidy (M-07) |
| `FlowchartNode`, `HANDLE`, `FLOWCHART_NODE_WIDTH` (180), `FLOWCHART_NODE_HEIGHT` (72) | `js/flowforge-designer/src/FlowchartNode.tsx` | used |
| `routeObstacleAware`, `routeLayered`, `polylinePointAt` | `js/flowforge-designer/src/routing.ts` | used for the splice test |
| `LabelledEdge`, `labelledEdgeTypes` | `js/flowforge-designer/src/LabelledEdge.tsx` | used |
| `validateWorkflow`, simulation | `js/flowforge-designer/src/simulation.ts` | used for overlays (M-14) |
| Store with zundo undo | `js/flowforge-designer/src/store.ts` | every M4 action that edits the graph is one undo step |
| Host test app | `js/flowforge-host-test/` | the Playwright target |

New files (all under `js/flowforge-designer/src/modeller/`):
- `palette.tsx`: palette list and keyboard add (M-01, M-06)
- `grid.ts`: snap (M-02)
- `splice.ts`: edge splice (M-03)
- `connectRules.ts`: refusal rules (M-04)
- `kindRules.ts`: per-kind validation (M-05)
- `keyboard.ts`: keyboard command map (M-06)
- `align.ts`: align and distribute (M-08)
- `clipboard.ts`: copy and paste (M-09)
- `swimlanes.ts`: lane grouping (M-11)
- `bpmn/import.ts`, `bpmn/export.ts`, `bpmn/fidelity.ts` (M-13)

Tests go in `js/flowforge-designer/__tests__/modeller/`.

## Work units

### U4-1. Kinds and types

Edit `types.ts`: add `"parallel_map"` and `"hibernate"` to `WorkflowStateKind`. The union then has 11 members and equals the engine's `StateKind` (`python/flowforge-core/src/flowforge/dsl/workflow_def.py` lines 51 to 64). Add state fields to the designer type mirroring M0 U0-6 (`timer_seconds`, `subworkflow_key`, `signal_name`, `subworkflow_input`, `subworkflow_output`, `subworkflow_close`, `subworkflow_timeout_seconds`, `hibernate_seconds`, `swimlane`, `sla.clock`, `sla.calendar_key`, `triggers`).

Test `__tests__/modeller/kinds.test.ts`:
- `kinds_match_engine`: read the engine's `StateKind` literal values from a generated fixture file `js/flowforge-designer/__tests__/fixtures/engine_state_kinds.json`. Create that fixture in this unit by reading the Python literal (copy the 11 strings; the test compares sets). The test asserts set equality.

Commit: `feat(designer): state kinds match the engine`

### U4-2. Palette and keyboard add

`palette.tsx` renders one item per kind (11), plus `transition`, `gate`, `note`. Each item is a `<button>` with `aria-label` set to the kind name, not an icon.

Drag: `onDragStart` sets `dataTransfer` to `application/flowforge-kind` and the kind. `onDrop` on the canvas calls `screenToFlowPosition` (ReactFlow 11 API, already used in `Designer.tsx`) then snaps (U4-3).

Keyboard (M-06): focus a palette item and press Enter. The new node is placed at the canvas centre, or to the right of the selected node when one is selected (offset `FLOWCHART_NODE_WIDTH + 40`). Id is `nextStateId(kind)`: the kind name plus the first free integer starting at 1 (for example `timer_3`). Put the new node in the store as one undo step.

Tests `__tests__/modeller/palette.test.tsx` (vitest and testing-library, jsdom):
- `palette_has_eleven_kinds`: 11 buttons with the kind names.
- `enter_adds_node_at_centre`: press Enter on `timer`, the store has one new `timer` state at the centre.
- `ids_increment`: two adds give `timer_1` and `timer_2`.

Commit: `feat(designer): palette with keyboard add`

### U4-3. Snap and splice

`grid.ts`: `snap(value: number, grid = 20): number` returns `Math.round(value / grid) * grid`.

`splice.ts`:

```ts
export interface SpliceResult { removedEdgeId: string; added: [Transition, Transition]; newStateId: string }
export function spliceNode(graph: Graph, edgeId: string, node: State): SpliceResult
```

Rule (M-03): the edge `A to B` becomes `A to N` (keeps the original transition id, and the original event name) and `N to B` (new id from `nextTransitionId`, event `"next"`). Undo restores the single edge.

Drop test: a dragged node is within 24 px of an edge midpoint (`polylineMidpoint` from `routing.ts`, or the straight-line midpoint for smoothstep). Use the hit radius constant `SPLICE_RADIUS = 24`.

Tests `__tests__/modeller/splice.test.ts`:
1. `splice_keeps_original_id`: edge `t1` from `a` to `b`, splice `n`. Result: `t1` from `a` to `n`; a new transition from `n` to `b`.
2. `splice_outside_radius_is_noop`: drop 25 px away. Graph unchanged.
3. `splice_undo_restores_edge`: one undo returns the single edge.

Commit: `feat(designer): snap grid and drop-on-edge splice`

### U4-4. Connect rules

`connectRules.ts`:

```ts
export type ConnectRefusal = "self_loop" | "duplicate_event" | "from_terminal" | "fork_needs_two" | "join_needs_two";
export function canConnect(graph: Graph, from: string, to: string, event: string): ConnectRefusal | null;
```

Rules (M-04):
- `self_loop`: `from === to` and the source kind is not `manual_review`.
- `duplicate_event`: an existing transition with the same `(from, event)`.
- `from_terminal`: the source is `terminal_success` or `terminal_fail`.
- `fork_needs_two` and `join_needs_two` are warnings checked at save, not refusals at connect time. `canConnect` returns null for them; `validateWorkflow` reports them.

The refusal text is shown in the status bar with `role="status"` (exact strings: `Cannot loop a node to itself.`, `This node already has a transition for "<event>".`, `Terminal states have no outgoing transitions.`).

Tests `__tests__/modeller/connectRules.test.ts`: one test per refusal, plus `manual_review_self_loop_allowed`.

Commit: `feat(designer): connect rules with status messages`

### U4-5. Kind validation

`kindRules.ts` returns badge errors per node (M-05):
- `timer` needs `timer_seconds >= 1`. Message `Timer needs a duration of at least 1 second.`
- `subworkflow` needs `subworkflow_key`. Message `Subworkflow needs a definition key.`
- `signal_wait` needs `signal_name`. Message `Signal wait needs a signal name.`
- `manual_review` with `form_spec_id` must name an existing form. Message `Form "<id>" does not exist.`

Tests `__tests__/modeller/kindRules.test.ts`: one case per rule and one passing case per kind.

Commit: `feat(designer): kind-specific validation badges`

### U4-6. Keyboard map for drag actions

`keyboard.ts` exports `KEYMAP`, a table with one row per action (M-06). Every row has a test.

| action | keys | behaviour |
|---|---|---|
| move | Arrow keys | move selected node 20 px |
| move far | Shift plus arrow | move 100 px |
| connect start | `C` | set pending source to selected node |
| connect target | Arrow or Tab to a node, then Enter | create transition if `canConnect` is null |
| connect cancel | Escape | clear pending source |
| splice | `S` on a selected edge, then pick a palette item, then Enter | runs `spliceNode` |

Each move is one undo step. Moves within one key repeat are merged into one step only when pressed within 500 ms (store uses zundo `handleSet`).

Tests `__tests__/modeller/keyboard.test.tsx`:
- `arrow_moves_20px`, `shift_arrow_moves_100px`.
- `c_then_enter_connects`.
- `escape_cancels_connect`.
- `splice_by_keyboard`.

Commit: `feat(designer): keyboard paths for every drag action`

### U4-7. Tidy, align, distribute, copy and paste

`align.ts`: `alignNodes(nodes, mode)` where mode is `left | right | top | bottom | centerH | centerV`, and `distribute(nodes, axis)`. Each returns new positions. Each action is one undo step. Requires two or more selected (M-08).

Tidy (M-07): reuse `layoutFlowchart`. One undo step.

`clipboard.ts`: `copySelection(graph, selectedIds)` returns a fragment. `pasteFragment(graph, fragment, offset=40)` assigns new ids (`<kind>_<n>` with the first free number) and offsets positions. Edges whose both ends are selected are copied (M-09).

Shortcuts: Cmd or Ctrl plus C, V, and Shift plus A (align menu). They are listed in the command palette.

Tests `__tests__/modeller/layout.test.ts`:
- `align_left_sets_same_x`.
- `distribute_equal_gaps`.
- `paste_new_ids`: copying `a` and `b` with an edge yields `a_2`, `b_2`, edge between them.
- `tidy_is_one_undo_step`.

Commit: `feat(designer): tidy, align, distribute, copy and paste`

### U4-8. Minimap, swimlanes, collapse

Minimap (M-10): `MiniMap` from `reactflow` in the canvas corner.

Swimlanes (M-11): `swimlanes.ts` groups nodes by `swimlane`. Lanes appear in first-appearance order over `states`. A lane is a background `rect` behind its nodes with its name as the label. Nodes without a lane sit in an unnamed band at the bottom.

Collapse (M-12): a `subworkflow` node has a toggle that shows only the child key and version. Collapsed state is view state, not part of the graph, and is not in undo history.

Tests `__tests__/modeller/swimlanes.test.ts`: lane order, unnamed band position. `__tests__/modeller/collapse.test.tsx`: toggle shows the key, not the other fields.

Commit: `feat(designer): minimap, swimlanes, and collapsible subworkflows`

### U4-9. BPMN subset: import

`bpmn/import.ts` exports `importBpmn(xml: string): { graph: Graph; report: FidelityReport }`. It uses `DOMParser` (browser and jsdom). No new dependency.

Element mapping (M-13). This table is the contract.

| BPMN element | designer state or transition | rule |
|---|---|---|
| `bpmn:startEvent` | initial state | the first start event becomes `initialState`; a second one is reported |
| `bpmn:endEvent` | `terminal_success` | `terminal_fail` when it has `bpmn:errorEventDefinition` |
| `bpmn:userTask` | `manual_review` | `name` becomes the state name |
| `bpmn:serviceTask` | `automatic` | |
| `bpmn:exclusiveGateway` | `automatic` | one outgoing transition per `sequenceFlow`; each `conditionExpression` becomes a guard with `kind: "expr"` |
| `bpmn:parallelGateway` | `parallel_fork` or `parallel_join` | fork when outgoing count is greater than incoming; otherwise join |
| `bpmn:intermediateCatchEvent` with `bpmn:timerEventDefinition` | `timer` | `timeDuration` in `PT<n>S` form only; other forms are reported |
| `bpmn:callActivity` | `subworkflow` | `calledElement` becomes `subworkflow_key` |
| `bpmn:sequenceFlow` | transition | `name` becomes the event; empty name gives event `next` |

Anything else (for example `bpmn:subProcess`, `bpmn:boundaryEvent`, message events, data objects, pools with more than one process) is added to the report and dropped. The report is shown before the import is applied. The user confirms or cancels.

`FidelityReport`: `{ dropped: Array<{ element: string; id: string; reason: string }>; warnings: string[] }`.

Tests `__tests__/modeller/bpmn-import.test.ts`, with fixtures under `__tests__/fixtures/bpmn/`:
1. `imports_claim_subset`: `claim-subset.bpmn` (start, user task, exclusive gateway, end) gives the expected states and transitions.
2. `reports_unsupported`: `boundary-event.bpmn` gives a `dropped` entry with the boundary event id.
3. `timer_iso_only`: `timer-cycle.bpmn` (`R/PT1H` form) is dropped and reported.

Commit: `feat(designer): BPMN subset import with fidelity report`

### U4-10. BPMN subset: export

`bpmn/export.ts` exports `exportBpmn(graph): string`. It writes the same elements in the same mapping, with `bpmn:definitions` as the root. Ids are kept.

Test `bpmn-roundtrip.test.ts`:
- `export_import_idempotent`: for each fixture, `exportBpmn(importBpmn(x).graph)` equals `exportBpmn(importBpmn(exportBpmn(importBpmn(x).graph)).graph)` after canonical whitespace. This is the same property as the adapter (A-02).

Commit: `feat(designer): BPMN subset export`

### U4-11. Overlay of validation and simulation

Validation badges already come from U4-5. The simulation trace from `simulation.ts` highlights visited nodes and taken edges with step numbers (M-14). The highlight is a CSS class, not a change to the graph.

Test `__tests__/modeller/overlay.test.tsx`: after a simulation of `submit`, the visited nodes have `data-step` 1..n in order.

Commit: `feat(designer): simulation trace overlay with step numbers`

### U4-12. Accessibility and host test

Playwright in `js/flowforge-host-test/`:
- `e2e/modeller-keyboard.spec.ts`: add a node, connect it, move it, and delete it with the keyboard only. Assert the status region text at each step.
- `e2e/modeller-axe.spec.ts`: run axe on the designer page. Zero violations of impact `serious` or `critical`.

Manual pass: add the modeller rows to `js/flowforge-host-test/SCREEN_READER_PASS.md`. Mark them unrun. Do not fill in a result.

Commit: `test(host): modeller keyboard and axe coverage`

## Acceptance criteria

- Every named test passes (`pnpm exec vitest run` from `js/flowforge-designer`). `pnpm exec tsc --noEmit -p .` is clean.
- Playwright specs pass in `js/flowforge-host-test`. Canary: one spec is run against a build with the keyboard handler disabled and is shown to fail.
- `dsl_adapter_idempotent` (M0) still passes after the kind change.
- BPMN round trip is idempotent on every fixture.
- Every drag action has a keyboard path listed in the `KEYMAP` table, and the help panel lists them.
- docs-qa clean. `docs/modeller.md` written: palette, keyboard, BPMN subset table, and the fidelity report.

## Commit order

1. `feat(designer): state kinds match the engine` (U4-1)
2. `feat(designer): palette with keyboard add` (U4-2)
3. `feat(designer): snap grid and drop-on-edge splice` (U4-3)
4. `feat(designer): connect rules with status messages` (U4-4)
5. `feat(designer): kind-specific validation badges` (U4-5)
6. `feat(designer): keyboard paths for every drag action` (U4-6)
7. `feat(designer): tidy, align, distribute, copy and paste` (U4-7)
8. `feat(designer): minimap, swimlanes, and collapsible subworkflows` (U4-8)
9. `feat(designer): BPMN subset import with fidelity report` (U4-9)
10. `feat(designer): BPMN subset export` (U4-10)
11. `feat(designer): simulation trace overlay with step numbers` (U4-11)
12. `test(host): modeller keyboard and axe coverage` (U4-12)
13. `docs(designer): modeller reference`

Push after each commit. No AI attribution lines.

## Not in scope

- Running BPMN. Import and export only (M-13).
- Real-time multi-user editing.
- A mobile layout for the canvas. The palette and property panel are usable at 320 px, but the canvas is desktop-first.
