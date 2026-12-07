# Mobile task app and BPMN 2.0 (P4)

## Mobile task app

The offline task inbox is installable as a progressive web app.

![FlowForge mobile task app](screenshots/mobile-tasks.png)


`js/flowforge-mobile` is an installable PWA (manifest + SVG icon + service
worker) with an offline-first human task inbox:

- `src/offline.ts` persists claim/complete actions in `localStorage` and
  replays them in order via `syncQueue`, keeping failures for the next sync.
- `src/app.ts` renders an accessible task list (main landmark, labelled
  list, labelled buttons, live `role="status"` sync banner), escaping all
  task text through `textContent`.
- `public/sw.js` caches the app shell, uses network-first fetches with a
  cache fallback, and forwards `SYNC_TASKS` messages to clients.
- Tests use a real `Storage` shim and verify queue ordering, retry, DOM
  semantics, service-worker registration, and shipped assets (10 tests).

**Native store binaries are not built here.** Shipping to App Store / Play
Store requires platform SDKs, signing credentials and store accounts;
those are external to this repository. The PWA is the installable,
offline-capable mobile deliverable available today.

## BPMN 2.0

The Python importer (`python/flowforge-jtbd/src/flowforge_jtbd/importers/bpmn.py`)
covers flow objects, gateways, intermediate/boundary events, lanes and message
flows. The modeller now has a matching namespace-tolerant JS implementation:

- `parse.ts` reads flow objects, gateways, events, lanes, conditions and
  BPMNDI coordinates, including ad-hoc subprocesses, transactions and
  choreography calls.
- `serialize.ts` emits BPMN 2.0 XML with escaped names, lane sets, event
  definitions, condition expressions and a BPMNDiagram plane.
- `validate.ts` reports concrete issues (missing start/end, duplicate or
  empty ids, dangling flow targets, unattached boundary events).
- `fidelity.ts` reports unknown extension elements; standard BPMN 2.0
  constructs no longer appear as gaps.

Round-trip, validation and fidelity tests live in
`js/flowforge-designer/__tests__/modeller/bpmn-full.test.ts`.
