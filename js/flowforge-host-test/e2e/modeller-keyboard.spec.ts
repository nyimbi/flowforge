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

async function selectState(page: import("@playwright/test").Page, name: string) {
  await page.getByTestId("command-palette-open").click();
  await page.getByTestId("command-palette-input").fill(`Select state: ${name}`);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.locator("body").evaluate((element) => (element as HTMLElement).focus());
}

async function selectTransition(page: import("@playwright/test").Page, id: string) {
  await page.getByTestId("command-palette-open").click();
  await page.getByTestId("command-palette-input").fill(`Select transition: ${id}`);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.locator("body").evaluate((element) => (element as HTMLElement).focus());
}

test("arrow key moves a selected state", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  await selectState(page, "Submitted");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("keyboard-status")).toContainText("Moved selection 20px horizontally");
});

test("c then selecting a target connects them", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  const before = Number((await page.getByTestId("status-transitions").innerText()).match(/\d+/)?.[0] ?? "0");
  await selectState(page, "Submitted");
  await page.keyboard.press("c");
  await expect(page.getByTestId("keyboard-status")).toContainText("Connect from submitted");
  await selectState(page, "Closed");
  await expect(page.getByTestId("keyboard-status")).toContainText("Connected");
  await expect(page.getByTestId("status-transitions")).toContainText(String(before + 1));
});

test("s splices a selected transition", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-canvas").click();
  const before = Number((await page.getByTestId("status-transitions").innerText()).match(/\d+/)?.[0] ?? "0");
  await selectTransition(page, "t1");
  await page.keyboard.press("s");
  await expect(page.getByTestId("keyboard-status")).toContainText("Spliced t1");
  await expect(page.getByTestId("status-transitions")).toContainText(String(before + 1));
});
