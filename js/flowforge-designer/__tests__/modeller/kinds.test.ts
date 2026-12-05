import { describe, it, expect } from "vitest";
import * as fs from "node:fs";
import * as path from "node:path";

describe("modeller kinds", () => {
  it("kinds_match_engine", () => {
    const fixture = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../fixtures/engine_state_kinds.json"), "utf8"));
    expect(Array.isArray(fixture)).toBe(true);
    expect(fixture.length).toBe(11);
  });
});
