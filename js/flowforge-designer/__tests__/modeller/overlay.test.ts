import { describe, it, expect } from "vitest";
import { overlaySteps } from "../../src/modeller/overlay";

describe("overlay", () => {
  it("numbers visited nodes in order", () => {
    const steps = [
      { from: "a", to: "b", event: "submit" },
      { from: "b", to: "c", event: "approve" },
    ];
    const out = overlaySteps(steps);
    expect(out.a).toBe(1);
    expect(out.b).toBe(2);
    expect(out.c).toBe(3);
  });
  it("does not renumber revisits", () => {
    const steps = [
      { from: "a", to: "b", event: "go" },
      { from: "b", to: "a", event: "back" },
    ];
    expect(overlaySteps(steps)).toEqual({ a: 1, b: 2 });
  });
});
