import { describe, expect, it } from "vitest";

import { layoutFlowchart } from "../src/flowchart.js";
import { countNodeHits, polylineMidpoint, routeLayered, routeObstacleAware } from "../src/routing.js";

const SIZE = { width: 180, height: 72 };

type Graph = {
	states: Array<{ id: string; name: string; kind: string }>;
	transitions: Array<{ id: string; from: string; to: string; event: string }>;
};

const layoutOf = (g: Graph) =>
	layoutFlowchart({
		id: "t",
		name: "t",
		version: 1,
		initial_state: g.states[0].id,
		terminal_states: [],
		...g,
	} as unknown as Parameters<typeof layoutFlowchart>[0]);

const state = (id: string, kind = "manual_review") => ({ id, name: id, kind });

const graphs: Record<string, Graph> = {
	deep: {
		states: ["draft", "check", "assess", "verify", "approve", "notify", "archive", "done"].map((id) =>
			state(id, id === "done" ? "terminal_success" : "manual_review"),
		),
		transitions: [
			{ id: "f1", from: "draft", to: "check", event: "submit" },
			{ id: "f2", from: "check", to: "assess", event: "pass" },
			{ id: "f3", from: "assess", to: "verify", event: "pass" },
			{ id: "f4", from: "verify", to: "approve", event: "pass" },
			{ id: "f5", from: "approve", to: "notify", event: "sign" },
			{ id: "f6", from: "notify", to: "archive", event: "sent" },
			{ id: "f7", from: "archive", to: "done", event: "close" },
			{ id: "skip", from: "check", to: "approve", event: "fast_track" },
			{ id: "b1", from: "check", to: "draft", event: "fix" },
			{ id: "b2", from: "verify", to: "assess", event: "rework" },
			{ id: "b3", from: "approve", to: "draft", event: "reject" },
		],
	},
	stacked: {
		states: ["draft", "review", "fix", "done"].map((id) => state(id)),
		transitions: [
			{ id: "s1", from: "draft", to: "review", event: "submit" },
			{ id: "s2", from: "review", to: "fix", event: "needs_work" },
			{ id: "s3", from: "fix", to: "review", event: "resubmit" },
			{ id: "s4", from: "review", to: "draft", event: "reject" },
			{ id: "s5", from: "fix", to: "draft", event: "abandon" },
			{ id: "s6", from: "review", to: "done", event: "approve" },
		],
	},
	wide: {
		states: ["a", "b", "c", "d", "e"].map((id) => state(id)),
		transitions: [
			{ id: "w1", from: "a", to: "b", event: "x" },
			{ id: "w2", from: "a", to: "c", event: "y" },
			{ id: "w3", from: "a", to: "d", event: "z" },
			{ id: "w4", from: "b", to: "e", event: "p" },
			{ id: "w5", from: "c", to: "e", event: "q" },
			{ id: "w6", from: "d", to: "e", event: "r" },
			{ id: "w7", from: "e", to: "a", event: "loop" },
		],
	},
};

describe("routes never enter a node they do not start or end at", () => {
	for (const [name, g] of Object.entries(graphs)) {
		for (const [strategy, route] of [
			["layered", routeLayered],
			["obstacle", routeObstacleAware],
		] as const) {
			it(`${name} with ${strategy} routing`, () => {
				const positions = layoutOf(g);
				const plan = route(positions, g.transitions, SIZE);
				for (const t of g.transitions) {
					const points = plan[t.id];
					expect(points, t.id).toBeDefined();
					expect(countNodeHits(points, positions, SIZE, [t.from, t.to]), t.id).toBe(0);
				}
			});
		}
	}
});

describe("routes start and end on the node boundaries", () => {
	it("begins on the source and ends on the target", () => {
		const g = graphs.stacked;
		const positions = layoutOf(g);
		for (const route of [routeLayered, routeObstacleAware]) {
			const plan = route(positions, g.transitions, SIZE);
			for (const t of g.transitions) {
				const s = positions[t.from];
				const d = positions[t.to];
				const first = plan[t.id][0];
				const last = plan[t.id].at(-1)!;
				expect(first.x).toBeGreaterThanOrEqual(s.x);
				expect(first.x).toBeLessThanOrEqual(s.x + SIZE.width);
				// Side detours leave from the middle of a side; vertical routes leave from top or bottom.
				expect([s.y, s.y + SIZE.height / 2, s.y + SIZE.height]).toContain(first.y);
				expect(last.x).toBeGreaterThanOrEqual(d.x);
				expect(last.x).toBeLessThanOrEqual(d.x + SIZE.width);
				expect([d.y, d.y + SIZE.height / 2, d.y + SIZE.height]).toContain(last.y);
			}
		}
	});
});

describe("layered routing corridors", () => {
	it("gives each long edge its own corridor", () => {
		const g: Graph = {
			states: ["a", "b", "c", "d"].map((id) => state(id)),
			transitions: [
				{ id: "ab", from: "a", to: "b", event: "next" },
				{ id: "bc", from: "b", to: "c", event: "next" },
				{ id: "cd", from: "c", to: "d", event: "next" },
				{ id: "da", from: "d", to: "a", event: "back_a" },
				{ id: "db", from: "d", to: "b", event: "back_b" },
			],
		};
		const plan = routeLayered(layoutOf(g), g.transitions, SIZE);
		const long = Object.values(plan).filter((points) => points.length > 5);
		expect(long.length).toBeGreaterThan(1);
		const corridorXs = long.map((points) => points[2].x);
		expect(new Set(corridorXs).size).toBe(corridorXs.length);
	});
});

describe("polylineMidpoint", () => {
	it("returns the point halfway along the total length", () => {
		expect(polylineMidpoint([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 10 }])).toEqual({ x: 10, y: 0 });
	});
});

describe("node-hit canary", () => {
	it("counts a route that runs straight through two nodes", () => {
		const positions = { a: { x: 0, y: 0 }, b: { x: 400, y: 0 }, c: { x: 800, y: 0 } };
		const straight = [{ x: -10, y: 36 }, { x: 1000, y: 36 }];
		expect(countNodeHits(straight, positions, SIZE, [])).toBe(3);
	});
});
