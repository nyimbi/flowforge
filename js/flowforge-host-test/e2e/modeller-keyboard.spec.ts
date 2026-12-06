import { test, expect } from "@playwright/test";

test("modeller keyboard add, connect, move, delete", async ({ page }) => {
  await page.goto("/");
  const status = page.getByRole("status");
  await expect(status).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(status).toContainText(/added/i);
  await page.keyboard.press("c");
  await page.keyboard.press("Enter");
  await expect(status).toContainText(/connected/i);
  await page.keyboard.press("ArrowRight");
  await expect(status).toContainText(/moved/i);
  await page.keyboard.press("Delete");
  await expect(status).toContainText(/deleted/i);
});
