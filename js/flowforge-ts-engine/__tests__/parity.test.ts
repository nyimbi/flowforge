import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { fire, replay, stateHash, type WorkflowDefLike } from "../src/index";

const root = join(process.cwd(), "../..");
const fixture = JSON.parse(
  readFileSync(join(root, "tests/cross_runtime/fixtures/fire_parity_v1.json"), "utf8"),
);

describe("cross-runtime fire parity", () => {
  it("matches the canonical fixture hashes", () => {
    expect(fixture.schema_version).toBe(1);
    for (const testCase of fixture.cases) {
      const definition = testCase.definition as WorkflowDefLike;
      const result = replay(definition, testCase.events as string[]);
      expect(result.state).toBe(testCase.expected.state);
      expect(result.transitionId).toBe(testCase.expected.transition_id);
      expect(stateHash(result.state, result.transitionId)).toBe(testCase.expected.hash);
    }
  });
});
