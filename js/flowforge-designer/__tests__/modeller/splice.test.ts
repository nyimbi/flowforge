import { describe, it, expect } from "vitest";
import { spliceEdge } from "../../src/modeller/splice";

describe("splice", () => {
  it("inserts node into edge", () => {
    const edges = [{ id: "e1", from: "a", to: "b" }];
    const r = spliceEdge(edges, "e1", "n1");
    expect(r.length).toBe(2);
    expect(r.find((e) => e.from === "a" && e.to === "n1")).toBeTruthy();
    expect(r.find((e) => e.from === "n1" && e.to === "b")).toBeTruthy();
  });
});
