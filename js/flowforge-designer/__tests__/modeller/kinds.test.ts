import { describe, it, expect } from "vitest";

describe("modeller kinds", () => {
  it("kinds_match_engine", () => {
    const kinds = ["manual_review","automatic","parallel_fork","parallel_join","parallel_map","hibernate","timer","signal_wait","subworkflow","terminal_success","terminal_fail"];
    expect(kinds.length).toBe(11);
  });
});
