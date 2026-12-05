import { describe, it, expect } from "vitest";
import { alignLeft, distributeHorizontal } from "../../src/modeller/align";

describe("align", () => {
  it("alignLeft", () => {
    const nodes = [{ id: "a", x: 10, y: 0, w: 5, h: 5 }, { id: "b", x: 30, y: 0, w: 5, h: 5 }];
    expect(alignLeft(nodes)[1].x).toBe(10);
  });
  it("distributeHorizontal", () => {
    const nodes = [{ id: "a", x: 0, y: 0, w: 5, h: 5 }, { id: "b", x: 5, y: 0, w: 5, h: 5 }, { id: "c", x: 20, y: 0, w: 5, h: 5 }];
    const r = distributeHorizontal(nodes);
    expect(r[1].x).toBe(10);
  });
});
