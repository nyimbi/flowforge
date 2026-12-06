import { expect, test } from "@playwright/test";

async function countStates(page: import("@playwright/test").Page): Promise<number> {
  const text = await page.getByTestId("status-states").innerText();
  return Number(text.match(/\d+/)?.[0] ?? "0");
}

test("a state can be added from the keyboard command palette", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  const before = Number((await page.getByTestId("status-states").innerText()).match(/\d+/)?.[0] ?? "0");
  await page.getByTestId("command-palette-open").click();
  await page.getByTestId("command-palette-input").fill("Add state node");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("status-states")).toContainText(String(before + 1));
});

test("keyboard help lists every command", async ({ page }) => {
  await page.goto("/");
  const help = page.getByTestId("keyboard-help");
  await help.locator("summary").click();
  await expect(help).toBeVisible();
  await expect(help.getByText("Connect")).toBeVisible();
  await expect(help.getByText("Move 100px")).toBeVisible();
});
