import { describe, it, expect } from "vitest";
import { checkKind } from "../../src/modeller/kindRules";

describe("kindRules", () => {
  it("timer needs duration", () => {
    expect(checkKind({ kind: "timer", timer_seconds: 0 })[0].message).toContain("at least 1 second");
    expect(checkKind({ kind: "timer", timer_seconds: 60 })).toEqual([]);
  });
  it("subworkflow needs key", () => {
    expect(checkKind({ kind: "subworkflow" })[0].code).toBe("subworkflow_key");
    expect(checkKind({ kind: "subworkflow", subworkflow_key: "sub" })).toEqual([]);
  });
  it("signal_wait needs name", () => {
    expect(checkKind({ kind: "signal_wait" })[0].code).toBe("signal_name");
    expect(checkKind({ kind: "signal_wait", signal_name: "go" })).toEqual([]);
  });
  it("manual_review form must exist", () => {
    expect(checkKind({ kind: "manual_review", form_spec_id: "f1" }, new Set(["f2"]))[0].message).toContain("does not exist");
    expect(checkKind({ kind: "manual_review", form_spec_id: "f1" }, new Set(["f1"]))).toEqual([]);
  });
});
