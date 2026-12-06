# Modeller keyboard canary evidence

Recorded 2026-12-06T12:53:31.454883+00:00. The global keydown listener was disabled in `Designer.tsx` and the named e2e spec was re-run; the source was restored immediately afterwards.

Exit code: `1` (non-zero expected)

```text
Running 2 tests using 1 worker

[1/2] e2e/modeller-keyboard.spec.ts:8:1 › modeller add and delete are reachable by keyboard
  1) e2e/modeller-keyboard.spec.ts:8:1 › modeller add and delete are reachable by keyboard ─────────

    Error: expect(locator).toBeVisible() failed

    Locator: getByTestId('command-palette')
    Expected: visible
    Timeout: 5000ms
    Error: element(s) not found

    Call log:
      - Expect "toBeVisible" getByTestId('command-palette') with timeout 5000ms
      - waiting for getByTestId('command-palette')


      13 |   // Add via the command palette (Ctrl+K), no pointer action on the canvas.
      14 |   await page.keyboard.press("Control+k");
    > 15 |   await expect(page.getByTestId("command-palette")).toBeVisible();
         |                                                     ^
      16 |   await page.getByTestId("command-palette-input").fill("Add state node");
      17 |   await page.keyboard.press("Tab");
      18 |   await page.keyboard.press("Enter");
        at /Users/nyimbiodero/src/pjs/flowforge/js/flowforge-host-test/e2e/modeller-keyboard.spec.ts:15:53

    Error Context: test-results/modeller-keyboard-modeller-d32d8-e-are-reachable-by-keyboard/error-context.md


[2/2] e2e/modeller-keyboard.spec.ts:31:1 › modeller keyboard shortcuts are announced
  2) e2e/modeller-keyboard.spec.ts:31:1 › modeller keyboard shortcuts are announced ────────────────

    Error: expect(locator).toBeFocused() failed

    Locator: getByTestId('command-palette-input')
    Expected: focused
    Timeout: 5000ms
    Error: element(s) not found

    Call log:
      - Expect "toBeFocused" getByTestId('command-palette-input') with timeout 5000ms
      - waiting for getByTestId('command-palette-input')


      34 |   const before = await countStates(page);
      35 |   await page.keyboard.press("Control+k");
    > 36 |   await expect(page.getByTestId("command-palette-input")).toBeFocused();
         |                                                           ^
      37 |   await page.getByTestId("command-palette-input").fill("Add state node");
      38 |   await page.keyboard.press("Tab");
      39 |   await page.keyboard.press("Enter");
        at /Users/nyimbiodero/src/pjs/flowforge/js/flowforge-host-test/e2e/modeller-keyboard.spec.ts:36:59

    Error Context: test-results/modeller-keyboard-modeller-keyboard-shortcuts-are-announced/error-context.md


  2 failed
    e2e/modeller-keyboard.spec.ts:8:1 › modeller add and delete are reachable by keyboard ──────────
    e2e/modeller-keyboard.spec.ts:31:1 › modeller keyboard shortcuts are announced ─────────────────
[WebServer] $ vite --config vite.config.ts
```
