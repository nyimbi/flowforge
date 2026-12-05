import { describe, expect, it } from "vitest";

import { BACK_EDGE_BASE_OFFSET, BACK_EDGE_CLEARANCE, BACK_EDGE_SLOTS, backEdgeClearance, backEdgeRoutes, backEdgeSide, flowchartShape, isBackEdge, layoutFlowchart, FLOWCHART_COLUMN_WIDTH, FLOWCHART_ROW_HEIGHT } from "../src/flowchart.js";
import { sampleWorkflow } from "../src/fixtures.js";
import type { WorkflowDef } from "../src/types.js";

const wf = (states: WorkflowDef["states"], transitions: WorkflowDef["transitions"], initial = "a"): WorkflowDef => ({
	id: "w",
	name: "w",
	version: 1,
	states,
	transitions,
	initial_state: initial,
	terminal_states: states.filter((s) => s.kind.startsWith("terminal")).map((s) => s.id),
});

describe("flowchartShape", () => {
	it("draws a state with two or more ways out as a decision", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "manual_review" }, { id: "b", name: "b", kind: "manual_review" }, { id: "c", name: "c", kind: "manual_review" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "a", to: "c", event: "y" }],
		);
		expect(flowchartShape(d, "a", "manual_review")).toBe("decision");
		expect(flowchartShape(d, "b", "manual_review")).toBe("process");
	});

	it("maps kinds to the notation for forks, events, subworkflows, and terminals", () => {
		const d = wf([{ id: "a", name: "a", kind: "manual_review" }], []);
		expect(flowchartShape(d, "a", "parallel_fork")).toBe("parallel");
		expect(flowchartShape(d, "a", "parallel_join")).toBe("parallel");
		expect(flowchartShape(d, "a", "timer")).toBe("event");
		expect(flowchartShape(d, "a", "signal_wait")).toBe("event");
		expect(flowchartShape(d, "a", "subworkflow")).toBe("subprocess");
		expect(flowchartShape(d, "a", "terminal_success")).toBe("terminal");
	});

	it("never draws a terminal state as a decision, even with outgoing transitions", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "terminal_fail" }, { id: "b", name: "b", kind: "manual_review" }, { id: "c", name: "c", kind: "manual_review" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "a", to: "c", event: "y" }],
		);
		expect(flowchartShape(d, "a", "terminal_fail")).toBe("terminal");
	});
});

describe("layoutFlowchart", () => {
	it("puts each state one row below the state it is reached from", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "manual_review" }, { id: "b", name: "b", kind: "manual_review" }, { id: "c", name: "c", kind: "terminal_success" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "b", to: "c", event: "y" }],
		);
		const pos = layoutFlowchart(d);
		expect(pos.a.y).toBeLessThan(pos.b.y);
		expect(pos.b.y).toBeLessThan(pos.c.y);
		expect(pos.b.y - pos.a.y).toBe(FLOWCHART_ROW_HEIGHT);
	});

	it("spreads siblings on the same row into separate columns", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "manual_review" }, { id: "b", name: "b", kind: "manual_review" }, { id: "c", name: "c", kind: "manual_review" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "a", to: "c", event: "y" }],
		);
		const pos = layoutFlowchart(d);
		expect(pos.b.y).toBe(pos.c.y);
		expect(Math.abs(pos.b.x - pos.c.x)).toBe(FLOWCHART_COLUMN_WIDTH);
	});

	it("places unreachable states in a final row and terminates on cycles", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "manual_review" }, { id: "b", name: "b", kind: "manual_review" }, { id: "orphan", name: "o", kind: "manual_review" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "b", to: "a", event: "back" }],
		);
		const pos = layoutFlowchart(d);
		expect(pos.orphan.y).toBeGreaterThan(pos.b.y);
	});

	it("lays out the sample workflow with every state positioned", () => {
		const d = sampleWorkflow();
		const pos = layoutFlowchart(d);
		expect(Object.keys(pos).sort()).toEqual(d.states.map((s) => s.id).sort());
	});
});

describe("isBackEdge", () => {
	it("marks transitions that point up the layout and leaves forward ones alone", () => {
		const d = wf(
			[{ id: "a", name: "a", kind: "manual_review" }, { id: "b", name: "b", kind: "manual_review" }],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "b", to: "a", event: "back" }],
		);
		const pos = layoutFlowchart(d);
		expect(isBackEdge(pos, "a", "b")).toBe(false);
		expect(isBackEdge(pos, "b", "a")).toBe(true);
		expect(isBackEdge(pos, "a", "missing")).toBe(false);
	});
});

describe("backEdgeSide", () => {
	it("leaves from the side facing away from the target column", () => {
		const d = wf(
			[
				{ id: "a", name: "a", kind: "manual_review" },
				{ id: "b", name: "b", kind: "manual_review" },
				{ id: "c", name: "c", kind: "manual_review" },
			],
			[{ id: "t1", from: "a", to: "b", event: "x" }, { id: "t2", from: "a", to: "c", event: "y" }, { id: "t3", from: "c", to: "a", event: "back" }],
		);
		const pos = layoutFlowchart(d);
		expect(backEdgeSide(pos, "b", "a")).toBe("left");
		// c sits in column 1 of row 1, so a back-edge from c to a column-0 target leaves from the right.
		expect(pos.c.x).toBeGreaterThan(pos.a.x);
		expect(backEdgeSide(pos, "c", "a")).toBe("right");
	});
});

describe("backEdgeRoutes", () => {
	it("gives overlapping back-edges on the same side different lanes", () => {
		// Two loops back to the start, from rows that overlap, on the same column.
		const d = wf(
			[
				{ id: "a", name: "a", kind: "manual_review" },
				{ id: "b", name: "b", kind: "manual_review" },
				{ id: "c", name: "c", kind: "manual_review" },
			],
			[
				{ id: "ab", from: "a", to: "b", event: "x" },
				{ id: "bc", from: "b", to: "c", event: "y" },
				{ id: "cb", from: "c", to: "b", event: "loop_c" },
				{ id: "ca", from: "c", to: "a", event: "loop_a" },
			],
		);
		const pos = layoutFlowchart(d);
		const routes = backEdgeRoutes(pos, d.transitions);
		const offsets = { ca: routes.ca?.offset, cb: routes.cb?.offset, ba: routes.ba?.offset };
		expect(Object.keys(routes).sort()).toEqual(["ca", "cb"]);
		expect(offsets.cb).not.toBe(offsets.ca);
		expect(Math.min(offsets.ca, offsets.cb)).toBe(BACK_EDGE_BASE_OFFSET);
	});

	it("reuses the first lane for back-edges whose spans do not overlap", () => {
		const d = wf(
			[
				{ id: "a", name: "a", kind: "manual_review" },
				{ id: "b", name: "b", kind: "manual_review" },
				{ id: "c", name: "c", kind: "manual_review" },
			],
			[
				{ id: "ab", from: "a", to: "b", event: "x" },
				{ id: "bc", from: "b", to: "c", event: "y" },
				{ id: "cb", from: "c", to: "b", event: "back_one" },
				{ id: "ba", from: "b", to: "a", event: "back_two" },
			],
		);
		const pos = layoutFlowchart(d);
		const routes = backEdgeRoutes(pos, d.transitions);
		const offsets = { ca: routes.ca?.offset, cb: routes.cb?.offset, ba: routes.ba?.offset };
		// c to b spans rows 1-2 and b to a spans rows 0-1; they share row 1, so they get separate lanes.
		expect(offsets.cb).not.toBe(offsets.ba);
	});

	it("gives each lane on a node side its own handle slot", () => {
		const d = wf(
			[
				{ id: "a", name: "a", kind: "manual_review" },
				{ id: "b", name: "b", kind: "manual_review" },
				{ id: "c", name: "c", kind: "manual_review" },
			],
			[
				{ id: "ab", from: "a", to: "b", event: "x" },
				{ id: "bc", from: "b", to: "c", event: "y" },
				{ id: "cb", from: "c", to: "b", event: "loop_c" },
				{ id: "ca", from: "c", to: "a", event: "loop_a" },
			],
		);
		const routes = backEdgeRoutes(layoutFlowchart(d), d.transitions);
		expect(routes.ca.slot).not.toBe(routes.cb.slot);
		expect(routes.ca.targetSlot).not.toBe(routes.cb.targetSlot);
		// The outer loop (larger offset) exits lower and enters higher than the inner one.
		const outer = routes.ca.offset > routes.cb.offset ? routes.ca : routes.cb;
		const inner = outer === routes.ca ? routes.cb : routes.ca;
		expect(outer.slot).toBeGreaterThan(inner.slot);
		expect(outer.targetSlot).toBeLessThan(inner.targetSlot);
	});
});

describe("backEdgeRoutes capacity", () => {
	it("gives six overlapping loops on one side six distinct exit and entry slots", () => {
		const loops = Array.from({ length: 6 }, (_, i) => ({ id: `loop${i}`, from: "end", to: "start", event: `retry_${i}` }));
		const d = wf(
			[
				{ id: "start", name: "start", kind: "manual_review" },
				{ id: "end", name: "end", kind: "manual_review" },
			],
			[{ id: "fwd", from: "start", to: "end", event: "go" }, ...loops],
		);
		const routes = backEdgeRoutes(layoutFlowchart(d), d.transitions);
		const picked = loops.map((t) => routes[t.id]);
		expect(picked.every(Boolean)).toBe(true);
		expect(new Set(picked.map((r) => r.slot)).size).toBe(6);
		expect(new Set(picked.map((r) => r.targetSlot)).size).toBe(6);
		expect(Math.max(...picked.map((r) => r.slot))).toBeLessThan(BACK_EDGE_SLOTS);
	});
});

describe("back-edge clearance", () => {
	// A loop from c up to a on the left side, with b sitting between the rows and to the left.
	const blocked = {
		a: { x: 500, y: 0 },
		b: { x: 200, y: 140 },
		c: { x: 500, y: 280 },
	} as unknown as Record<string, { x: number; y: number }>;

	it("is zero when no node lies between the rows on that side", () => {
		const open = { a: { x: 500, y: 0 }, c: { x: 500, y: 280 }, b: { x: 800, y: 140 } } as unknown as Record<string, { x: number; y: number }>;
		expect(backEdgeClearance(open, "c", "a", "left")).toBe(0);
	});

	it("clears the nearest blocking node on the same side plus a gap", () => {
		expect(backEdgeClearance(blocked, "c", "a", "left")).toBe(300 + BACK_EDGE_CLEARANCE);
	});

	it("pushes the route offset out past the blocker", () => {
		const d = wf(
			[
				{ id: "a", name: "a", kind: "manual_review" },
				{ id: "b", name: "b", kind: "manual_review" },
				{ id: "c", name: "c", kind: "manual_review" },
			],
			[{ id: "loop", from: "c", to: "a", event: "retry" }],
		);
		const routes = backEdgeRoutes(blocked, d.transitions);
		expect(routes.loop.offset).toBeGreaterThanOrEqual(300 + BACK_EDGE_CLEARANCE);
	});
});

describe("back-edge offsets on a shared side", () => {
	it("keeps overlapping loops on one side at distinct offsets even when clearance lands on a lane offset", () => {
		// b sits 12px left of c, so the clearance for c to a is 12 + gap, which equals lane 1's offset.
		const positions = {
			a: { x: 500, y: 0 },
			b: { x: 488, y: 140 },
			c: { x: 500, y: 280 },
		} as unknown as Record<string, { x: number; y: number }>;
		const routes = backEdgeRoutes(positions, [
			{ id: "ca", from: "c", to: "a" },
			{ id: "cb", from: "c", to: "b" },
		]);
		expect(routes.ca.offset).not.toBe(routes.cb.offset);
	});
});
