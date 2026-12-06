/** U5-8: the ops console depends on React and the runtime client, never reactflow. */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const manifest = JSON.parse(
  readFileSync(resolve(process.cwd(), "package.json"), "utf8"),
) as { dependencies?: Record<string, string>; devDependencies?: Record<string, string> };

const dependencies = manifest.dependencies ?? {};

describe("ops-console dependencies", () => {
  it("depends on react", () => {
    expect(dependencies.react).toBeDefined();
  });

  it("depends on @flowforge/runtime-client", () => {
    expect(dependencies["@flowforge/runtime-client"]).toBeDefined();
  });

  it("does not depend on reactflow", () => {
    expect(dependencies.reactflow).toBeUndefined();
    expect(manifest.devDependencies?.reactflow).toBeUndefined();
  });
});
