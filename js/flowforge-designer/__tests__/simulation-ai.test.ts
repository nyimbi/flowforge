import { describe, it, expect } from "vitest";
import fixture from "../../../tests/cross_runtime/fixtures/ai_replay_cases.json";
import { replayAiCall } from "../src/simulation";

describe("ai replay parity", () => {
  for (const c of fixture) {
    it(c.name, () => {
      expect(replayAiCall(c.recorded_ai as Record<string, { output: unknown }>, c.state).kind).toBe(c.expected_kind);
    });
  }
});
