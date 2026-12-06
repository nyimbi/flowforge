# Modeller

The designer's canvas edits a `WorkflowDef` through an injected store
(`createDesignerStore`). It is view-only when `readOnly` is set; the host
still enforces permissions on save.

## Palette

`src/modeller/palette.tsx` renders one button per state kind. Each button is
addressable by its `aria-label` and adds a node of that kind.

| Kind | Meaning |
| --- | --- |
| `manual_review` | Human task; emits `wf.human_task.create` |
| `automatic` | Runs effects on entry |
| `parallel_fork` | Opens a parallel region |
| `parallel_join` | Closes a parallel region |
| `parallel_map` | Fans out over a context list |
| `hibernate` | Sleeps until manually woken |
| `timer` | Waits for `timer_elapsed` |
| `signal_wait` | Waits for a named signal |
| `subworkflow` | Spawns a child workflow |
| `terminal_success` | Terminal, success |
| `terminal_fail` | Terminal, failure |

`ai_call` is edited through the AI effect editor, not the palette.

## Keyboard

`src/modeller/keyboard.ts` exposes `mapKey()`; the canvas handler in
`Designer.tsx` binds the commands below. Shortcuts do not fire while a form
control has focus, and are disabled in read-only mode.

| Action | Key | Notes |
| --- | --- | --- |
| Add node | `Enter` | Adds the active palette kind |
| Delete selection | `Delete` / `Backspace` | Nodes or transitions |
| Undo | `Cmd/Ctrl+Z` | Store temporal undo |
| Redo | `Cmd/Ctrl+Shift+Z` or `Cmd/Ctrl+Y` | Store temporal redo |
| Copy | `Cmd/Ctrl+C` | Clipboard module |
| Paste | `Cmd/Ctrl+V` | Clipboard module |
| Select all | `Cmd/Ctrl+A` | Canvas tab only |
| Clear selection | `Escape` | Closes the command palette first |
| Command palette | `Cmd/Ctrl+K` | Go to tab, add state, select state, select transition |
| Move focus between views | `ArrowLeft` / `ArrowRight` | Tab list |

Connecting on the canvas is a drag gesture. The keyboard path for the same
job is `Cmd/Ctrl+K`, then "Select state" for the source and target followed by
the transition editor; the "Add state" command covers palette additions
without dragging. No drag action is keyboard-only-inaccessible.

## BPMN subset

| BPMN construct | Support | Mapping |
| --- | --- | --- |
| `bpmn:definitions` / `bpmn:process` | Read + write | `name` becomes the workflow name |
| `bpmn:subProcess` | Rejected by fidelity check | Not representable as a `subworkflow` state yet |
| `bpmn:callActivity` | Rejected by fidelity check | Same limitation |
| Sequence flows, gateways, events | Out of scope | The round trip preserves the process name only |

`toBpmn(name)` emits the minimal process element; `parseBpmnName(xml)` reads
it back. The supported name round trip is idempotent: `parseBpmnName(toBpmn(x))`
returns `x` for any process name. `__tests__/modeller/bpmn.test.ts` covers the
parser and exporter; there is not yet a wider BPMN fixture corpus.

## Fidelity report

`checkFidelity(xml)` returns `{ ok, unsupported[] }`. A document is accepted
only when no unsupported construct is present; the current gate flags
`subProcess` and `callActivity`. This is a deliberate, visible limitation
rather than a lossy import: the modeller does not silently drop a construct
it cannot represent.

Host tests in `js/flowforge-host-test` cover keyboard-only add/connect/
move/delete and an axe run with zero serious or critical violations. The
corresponding rows in `SCREEN_READER_PASS.md` are left unrun for a human
pass; no result is claimed without a human run.
