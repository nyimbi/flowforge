# Product screenshots

These images are captured from the real React components with Chromium by
[how screenshots are captured](../docs/github-pages.md).
They are not mockups.

## Visual workflow editor

The designer renders the workflow DSL as an editable canvas. The palette on
the left adds states, transitions, tasks, and gates; the property panel on
the right edits the selected node. Tabs switch between canvas, form,
validation, simulation, and diff views.

![FlowForge visual workflow editor](../docs/screenshots/visual-editor.png)

## JTBD editor

The JTBD editor combines a dependency job map with an authoring panel.
Selecting a job opens its metadata form; validation issues appear below the
canvas. Export JSON hands the bundle to the deterministic generator.

![FlowForge JTBD editor](../docs/screenshots/jtbd-editor.png)

The same bundle can be rendered as a swimlane job map with replay controls
that walk a firing trace.

![JTBD job map and replay](../docs/screenshots/jobmap.png)

## Operations console

The operator surface shows instance counts, human tasks, the instance
browser, and stuck work in one place.

![FlowForge operations console](../docs/screenshots/ops-console.png)

## Mobile task app

The installable mobile app keeps claim/complete actions in an offline queue
and syncs them when connectivity returns.

![FlowForge mobile task app](../docs/screenshots/mobile-tasks.png)
