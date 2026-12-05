import { describe, it, expect } from "vitest";
import { snap, snapPoint } from "../../src/modeller/grid";

describe("grid", () => {
  it("snaps to grid", () => {
    expect(snap(13, 20)).toBe(20);
    expect(snap(27, 20)).toBe(20);
    expect(snapPoint({ x: 13, y: 27 })).toEqual({ x: 20, y: 20 });
  });
});
