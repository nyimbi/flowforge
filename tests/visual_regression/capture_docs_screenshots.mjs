/** Capture real component screenshots for the documentation site. */

import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../..");
const harnessDir = path.join(repoRoot, "tests/visual_regression");
const outputDir = path.join(repoRoot, "docs/screenshots");
const port = 4177;
const base = `http://127.0.0.1:${port}`;

const pages = [
  { route: "designer", name: "visual-editor", width: 1440, height: 820, click: null },
  { route: "jtbd-editor", name: "jtbd-editor", width: 1440, height: 900, click: '[data-testid^="rf__node"]' },
  { route: "jobmap", name: "jobmap", width: 1440, height: 900, click: null },
  { route: "ops-console", name: "ops-console", width: 1440, height: 900, click: null },
  { route: "mobile", name: "mobile-tasks", width: 430, height: 800, click: null },
];

async function waitForServer() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      const response = await fetch(base);
      if (response.ok) return;
    } catch (_) {}
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("documentation harness did not start");
}

async function main() {
  mkdirSync(outputDir, { recursive: true });
  const server = spawn(
    "pnpm",
    ["exec", "vite", "--config", "docs-harness/vite.config.ts", "--port", String(port), "--strictPort"],
    { cwd: harnessDir, stdio: "inherit" },
  );
  let browser;
  try {
    await waitForServer();
    browser = await chromium.launch({ headless: true });
    for (const pageSpec of pages) {
      const context = await browser.newContext({
        viewport: { width: pageSpec.width, height: pageSpec.height },
        deviceScaleFactor: 1,
      });
      const page = await context.newPage();
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`${base}/${pageSpec.route}`, { waitUntil: "networkidle" });
      await page.waitForSelector('body[data-screenshot-ready="1"]', { timeout: 20_000 });
      if (pageSpec.click) await page.locator(pageSpec.click).first().click();
      await page.evaluate(() => document.fonts.ready);
      await page.screenshot({ path: path.join(outputDir, `${pageSpec.name}.png`) });
      if (errors.length) throw new Error(`${pageSpec.route}: ${errors.join("; ")}`);
      console.log(`captured ${pageSpec.name}.png`);
      await context.close();
    }
  } finally {
    if (browser) await browser.close();
    server.kill("SIGTERM");
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
