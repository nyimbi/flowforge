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

import { overviewFromCounts, actionFor } from "../src/index";

describe("ops console overview", () => {
  it("builds overview from counts", () => {
    const o = overviewFromCounts(5, 2, { pending: 1, inFlight: 0, dead: 0 });
    expect(o.active).toBe(5);
    expect(o.queue.dead).toBe(0);
  });
  it("maps row status to next action", () => {
    expect(actionFor({ status: "dead" })).toBe("retry");
    expect(actionFor({ status: "pending" })).toBe("inspect");
    expect(actionFor({ status: "dispatched" })).toBe("open_instance");
  });
});
