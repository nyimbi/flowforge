import { describe, it, expect } from "vitest";
import { stuckSummary, type StuckItem } from "../src/index";

describe("ops console", () => {
  it("summarises stuck instances", () => {
    const items: StuckItem[] = [
      { instance_id: "a", def_key: "d", state: "review", idle_seconds: 100, threshold_seconds: 50 },
      { instance_id: "b", def_key: "d", state: "review", idle_seconds: 300, threshold_seconds: 50 },
    ];
    expect(stuckSummary(items)).toEqual({ count: 2, worst: 300 });
  });
});
