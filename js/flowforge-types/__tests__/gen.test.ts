import { spawnSync } from "child_process";
import { cpSync, mkdtempSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { dirname, resolve } from "path";
import { fileURLToPath } from "url";
import { describe, expect, it } from "vitest";

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function runCheck(outDir: string) {
  return spawnSync("pnpm", ["exec", "tsx", "scripts/gen.ts", "--check"], {
    cwd: packageRoot,
    encoding: "utf-8",
    env: {
      ...process.env,
      FLOWFORGE_TYPES_OUT_DIR: outDir,
    },
  });
}

describe("schema type generator drift check", () => {
  it("passes for generated outputs and fails when a generated type drifts", () => {
    const outDir = mkdtempSync(resolve(tmpdir(), "flowforge-types-drift-"));
    cpSync(resolve(packageRoot, "src"), outDir, { recursive: true });

    const clean = runCheck(outDir);
    expect(clean.status).toBe(0);
    expect(clean.stdout).toContain("up to date");

    writeFileSync(resolve(outDir, "workflow_def.ts"), "// stale generated file\n");

    const drifted = runCheck(outDir);
    expect(drifted.status).toBe(1);
    expect(drifted.stderr).toContain("Generated TypeScript schema types are out of date");
    expect(drifted.stderr).toContain("workflow_def.ts");
  }, 15000);
});
