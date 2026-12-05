# Screen-reader pass: designer in the host test app

Run this pass by hand with a real screen reader. Automated checks (axe, the accessibility tree in headless Chromium) do not replace it.

## Setup

1. From `js/`, run `pnpm --filter @flowforge/host-test dev`. The app serves on `http://127.0.0.1:5400`.
2. Use one of these pairs. Record which you used.
   - NVDA with Firefox or Chrome on Windows.
   - VoiceOver with Safari on macOS (Cmd+F5 to turn it on).
3. Start with a fresh page load. Clear `localStorage` if a saved workflow is present.

## Checks

For each check, record the spoken output in the Result column. Mark Pass, Fail, or Partial.

| # | Action | Expected announcement | Result |
|---|--------|-----------------------|--------|
| 1 | Land on the page | Page heading "Workflow editor (host test app)" is read first | |
| 2 | Move through the Role select | Label "Role" and the current value "editor" | |
| 3 | Change Role to "viewer" | Save button is announced as dimmed or unavailable | |
| 4 | Activate Save as viewer | Status region reads "Not saved: the viewer role cannot change workflows." | |
| 5 | Tab through the tab bar | Each tab reads its name and "tab, N of 6, selected" or "not selected" | |
| 6 | Press Right and Left arrows on the tab bar | Focus moves between tabs and the newly selected tab is announced | |
| 7 | Open the "overview" tab | Heading and figures are read. Loading and error text is announced | |
| 8 | Open the "validation" tab | Validation counts are read as text, with colour not needed to tell them apart | |
| 9 | Open the "simulation" tab, type `submit` in Events | Final state and Terminated values are read in order | |
| 10 | Open the "diff" tab | Impact badges (breaking, additive, cosmetic) are read as words | |
| 11 | Open the canvas tab, tab into the graph | Each state reads its name and kind | |
| 12 | Tab onto an edge | Edge reads its event name (for example "submit") | |
| 13 | Press the command palette button | Name reads "Command palette" with the shortcut | |
| 14 | Switch to Flowchart layout | Layout toggle reads pressed or not pressed | |
| 15 | Open the Form tab, add a field with a duplicate ID | Guardrail message is read as an alert | |

## Known limits to note in the result

- Flowchart routing is checked visually only. A screen reader announces the nodes and edges, not the geometry.
- Eight loops per node side is the most the routing supports. Loops that cross other nodes are not handled.

## Result

- Screen reader and version:
- Browser and version:
- Date:
- Tester role:
- Checks passed:
- Checks failed (with the spoken text):
- Checks partial:
