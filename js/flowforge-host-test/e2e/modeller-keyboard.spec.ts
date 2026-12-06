import { expect, test } from "@playwright/test";

async function countStates(page: import("@playwright/test").Page): Promise<number> {
  const text = await page.getByTestId("status-states").innerText();
  return Number(text.match(/\d+/)?.[0] ?? "0");
}

test("modeller add and delete are reachable by keyboard", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  const before = await countStates(page);

  // Add via the command palette (Ctrl+K), no pointer action on the canvas.
  await page.keyboard.press("Control+k");
  await expect(page.getByTestId("command-palette")).toBeVisible();
  await page.getByTestId("command-palette-input").fill("Add state node");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("status-states")).toContainText(String(before + 1));

  // Select the new state with the keyboard, then delete it with Delete.
  await page.keyboard.press("Control+k");
  await page.getByTestId("command-palette-input").fill("Select state:");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("status-selection")).toContainText("Selection:");
  await page.keyboard.press("Delete");
  await expect(page.getByTestId("status-states")).toContainText(String(before));
});

test("modeller keyboard shortcuts are announced", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  const before = await countStates(page);
  await page.keyboard.press("Control+k");
  await expect(page.getByTestId("command-palette-input")).toBeFocused();
  await page.getByTestId("command-palette-input").fill("Add state node");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("status-states")).toContainText(String(before + 1));
  await expect(page.getByTestId("designer-statusbar")).toBeVisible();
});
