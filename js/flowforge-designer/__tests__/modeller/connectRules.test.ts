import { describe, it, expect } from "vitest";
import { canConnect } from "../../src/modeller/connectRules";

describe("connectRules", () => {
  it("refuses from terminal", () => {
    const r = canConnect({ fromKind: "terminal_success", toKind: "manual_review", existingEdges: [] });
    expect(r.ok).toBe(false);
  });
  it("allows normal", () => {
    const r = canConnect({ fromKind: "manual_review", toKind: "manual_review", existingEdges: [] });
    expect(r.ok).toBe(true);
  });
});
