import type { FlowchartPosition } from "./flowchart.js";

export interface Point {
	x: number;
	y: number;
}

export interface NodeSize {
	width: number;
	height: number;
}

export interface RouteTransition {
	id: string;
	from: string;
	to: string;
}

/** Orthogonal polyline per transition id. */
export type RoutePlan = Record<string, Point[]>;

/**
 * Obstacle-aware: each edge takes the candidate path with the fewest node hits,
 * then the fewest crossings with paths already placed, then the shortest length.
 * Layered: long edges run through a corridor beyond the layout's last column,
 * with a dummy waypoint on each intermediate level, so they never enter a node.
 */
export type RouteStrategy = "obstacle" | "layered";

/** Space kept between a route and the nodes beside it. */
export const ROUTE_CLEARANCE = 24;
/** Spacing between parallel runs in one corridor. */
const LANE_STEP = 8;
/** Sideways offset of upward layered edges, so they do not overlap downward ones. */
const UPWARD_OFFSET = 12;
const NODE_HIT_COST = 1000;
const CROSSING_COST = 50;

interface Box {
	left: number;
	right: number;
	top: number;
	bottom: number;
}

const boxOf = (p: FlowchartPosition, s: NodeSize): Box => ({
	left: p.x,
	right: p.x + s.width,
	top: p.y,
	bottom: p.y + s.height,
});

/** Whether an orthogonal segment passes through a box's interior. Touching an edge does not count. */
const segmentHitsBox = (a: Point, b: Point, box: Box): boolean => {
	if (a.x === b.x) {
		if (a.x <= box.left || a.x >= box.right) return false;
		return Math.max(a.y, b.y) > box.top && Math.min(a.y, b.y) < box.bottom;
	}
	if (a.y === b.y) {
		if (a.y <= box.top || a.y >= box.bottom) return false;
		return Math.max(a.x, b.x) > box.left && Math.min(a.x, b.x) < box.right;
	}
	return true; // diagonal segments are never produced; treat them as blocked
};

const overlaps = (a1: number, a2: number, b1: number, b2: number): boolean =>
	Math.min(Math.max(a1, a2), Math.max(b1, b2)) > Math.max(Math.min(a1, a2), Math.min(b1, b2));

/** Whether two orthogonal segments cross or run along each other. Shared end points do not count. */
const segmentsCross = (a: Point, b: Point, c: Point, d: Point): boolean => {
	const abVertical = a.x === b.x;
	const cdVertical = c.x === d.x;
	if (abVertical && cdVertical) return a.x === c.x && overlaps(a.y, b.y, c.y, d.y);
	if (!abVertical && !cdVertical) return a.y === c.y && overlaps(a.x, b.x, c.x, d.x);
	const [v1, v2, h1, h2] = abVertical ? [a, b, c, d] : [c, d, a, b];
	const x = v1.x;
	const y = h1.y;
	return (
		x > Math.min(h1.x, h2.x) &&
		x < Math.max(h1.x, h2.x) &&
		y > Math.min(v1.y, v2.y) &&
		y < Math.max(v1.y, v2.y)
	);
};

const segmentsOf = (points: Point[]): Array<[Point, Point]> =>
	points.slice(1).map((p, i) => [points[i], p]);

const scoreRoute = (points: Point[], obstacles: Box[], placed: Point[][]): number => {
	let hits = 0;
	let crossings = 0;
	let length = 0;
	for (const [a, b] of segmentsOf(points)) {
		length += Math.abs(a.x - b.x) + Math.abs(a.y - b.y);
		for (const box of obstacles) if (segmentHitsBox(a, b, box)) hits += 1;
		for (const other of placed) {
			for (const [c, d] of segmentsOf(other)) if (segmentsCross(a, b, c, d)) crossings += 1;
		}
	}
	return hits * NODE_HIT_COST + crossings * CROSSING_COST + length * 0.01;
};

interface Candidate {
	points: Point[];
	side?: "left" | "right";
}

const candidatesFor = (
	source: FlowchartPosition,
	target: FlowchartPosition,
	size: NodeSize,
	all: Box[],
	lanes: { left: number; right: number },
): Candidate[] => {
	const sb = boxOf(source, size);
	const tb = boxOf(target, size);
	const sx = source.x + size.width / 2;
	const tx = target.x + size.width / 2;
	const sMid = source.y + size.height / 2;
	const tMid = target.y + size.height / 2;
	const out: Candidate[] = [];

	if (tb.top >= sb.bottom) {
		const g = (sb.bottom + tb.top) / 2;
		out.push({
			points: [
				{ x: sx, y: sb.bottom },
				{ x: sx, y: g },
				{ x: tx, y: g },
				{ x: tx, y: tb.top },
			],
		});
	}
	if (tb.bottom <= sb.top) {
		const g = (tb.bottom + sb.top) / 2;
		out.push({
			points: [
				{ x: sx, y: sb.top },
				{ x: sx, y: g },
				{ x: tx, y: g },
				{ x: tx, y: tb.bottom },
			],
		});
	}
	const below = Math.max(sb.bottom, tb.bottom) + ROUTE_CLEARANCE;
	out.push({
		points: [
			{ x: sx, y: sb.bottom },
			{ x: sx, y: below },
			{ x: tx, y: below },
			{ x: tx, y: tb.bottom },
		],
	});
	const above = Math.min(sb.top, tb.top) - ROUTE_CLEARANCE;
	out.push({
		points: [
			{ x: sx, y: sb.top },
			{ x: sx, y: above },
			{ x: tx, y: above },
			{ x: tx, y: tb.top },
		],
	});
	const leftX =
		Math.min(...all.map((b) => b.left)) - ROUTE_CLEARANCE - lanes.left * LANE_STEP;
	out.push({
		side: "left",
		points: [
			{ x: source.x, y: sMid },
			{ x: leftX, y: sMid },
			{ x: leftX, y: tMid },
			{ x: target.x, y: tMid },
		],
	});
	const rightX =
		Math.max(...all.map((b) => b.right)) + ROUTE_CLEARANCE + lanes.right * LANE_STEP;
	out.push({
		side: "right",
		points: [
			{ x: sb.right, y: sMid },
			{ x: rightX, y: sMid },
			{ x: rightX, y: tMid },
			{ x: tb.right, y: tMid },
		],
	});
	return out;
};

/** Obstacle-aware routing. Edges are placed in declaration order. */
export const routeObstacleAware = (
	positions: Record<string, FlowchartPosition>,
	transitions: ReadonlyArray<RouteTransition>,
	size: NodeSize,
): RoutePlan => {
	const ids = Object.keys(positions);
	const all = ids.map((id) => boxOf(positions[id], size));
	const placed: Point[][] = [];
	const lanes = { left: 0, right: 0 };
	const plan: RoutePlan = {};
	for (const t of transitions) {
		const source = positions[t.from];
		const target = positions[t.to];
		if (!source || !target) continue;
		const obstacles = ids
			.filter((id) => id !== t.from && id !== t.to)
			.map((id) => boxOf(positions[id], size));
		let best: { candidate: Candidate; score: number } | null = null;
		for (const candidate of candidatesFor(source, target, size, all, lanes)) {
			const score = scoreRoute(candidate.points, obstacles, placed);
			if (best === null || score < best.score) best = { candidate, score };
		}
		if (best === null) continue;
		if (best.candidate.side) lanes[best.candidate.side] += 1;
		plan[t.id] = best.candidate.points;
		placed.push(best.candidate.points);
	}
	return plan;
};

/**
 * Layered routing. Edges between adjacent levels use the gap between them.
 * Longer edges go out to a corridor past the last column and pass a waypoint on
 * each intermediate level. The corridor never meets a node.
 */
export const routeLayered = (
	positions: Record<string, FlowchartPosition>,
	transitions: ReadonlyArray<RouteTransition>,
	size: NodeSize,
): RoutePlan => {
	const ids = Object.keys(positions);
	const maxRight = Math.max(...ids.map((id) => positions[id].x + size.width));
	const levels = [...new Set(ids.map((id) => positions[id].y))].sort((a, b) => a - b);
	let corridor = 0;
	const plan: RoutePlan = {};
	for (const t of transitions) {
		const source = positions[t.from];
		const target = positions[t.to];
		if (!source || !target) continue;
		// Upward edges sit beside downward ones between the same pair, not on top of them.
		const down = target.y > source.y;
		const sx = source.x + size.width / 2 + (down ? 0 : UPWARD_OFFSET);
		const tx = target.x + size.width / 2 + (down ? 0 : UPWARD_OFFSET);

		if (source.y === target.y) {
			const sb = source.y + size.height;
			const below = sb + ROUTE_CLEARANCE;
			plan[t.id] = [
				{ x: sx, y: sb },
				{ x: sx, y: below },
				{ x: tx, y: below },
				{ x: tx, y: sb },
			];
			continue;
		}

		const start = { x: sx, y: down ? source.y + size.height : source.y };
		const end = { x: tx, y: down ? target.y : target.y + size.height };
		const sLevel = levels.indexOf(source.y);
		const tLevel = levels.indexOf(target.y);
		const gapNearSource = down
			? (source.y + size.height + levels[sLevel + 1]) / 2
			: (levels[sLevel - 1] + size.height + source.y) / 2;
		const gapNearTarget = down
			? (levels[tLevel - 1] + size.height + target.y) / 2
			: (target.y + size.height + levels[tLevel + 1]) / 2;

		if (Math.abs(sLevel - tLevel) === 1) {
			plan[t.id] = [
				start,
				{ x: start.x, y: gapNearSource },
				{ x: end.x, y: gapNearSource },
				end,
			];
			continue;
		}

		const xd = maxRight + 2 * ROUTE_CLEARANCE + corridor * LANE_STEP;
		corridor += 1;
		const between: number[] = [];
		if (down) for (let i = sLevel + 1; i < tLevel; i += 1) between.push(i);
		else for (let i = sLevel - 1; i > tLevel; i -= 1) between.push(i);
		const dummies = between.map((i) => ({ x: xd, y: levels[i] + size.height / 2 }));
		plan[t.id] = [
			start,
			{ x: start.x, y: gapNearSource },
			{ x: xd, y: gapNearSource },
			...dummies,
			{ x: xd, y: gapNearTarget },
			{ x: end.x, y: gapNearTarget },
			end,
		];
	}
	return plan;
};

/** SVG path for an orthogonal polyline. */
export const polylinePath = (points: Point[]): string =>
	points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");

/** Point at a fraction (0 to 1) of a polyline's length. Places the event label. */
export const polylinePointAt = (points: Point[], fraction: number): Point => {
	const segments = segmentsOf(points);
	const lengths = segments.map(([a, b]) => Math.abs(a.x - b.x) + Math.abs(a.y - b.y));
	const total = lengths.reduce((sum, n) => sum + n, 0);
	if (total === 0) return points[0] ?? { x: 0, y: 0 };
	let remaining = total * Math.min(1, Math.max(0, fraction));
	for (let i = 0; i < segments.length; i += 1) {
		const [a, b] = segments[i];
		if (remaining <= lengths[i]) {
			const f = lengths[i] === 0 ? 0 : remaining / lengths[i];
			return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f };
		}
		remaining -= lengths[i];
	}
	return points[points.length - 1];
};

export const polylineMidpoint = (points: Point[]): Point => polylinePointAt(points, 0.5);

/** Number of node interiors an orthogonal polyline passes through, ignoring the excluded ids. */
export const countNodeHits = (
	points: Point[],
	positions: Record<string, FlowchartPosition>,
	size: NodeSize,
	exclude: string[],
): number => {
	let hits = 0;
	for (const [id, p] of Object.entries(positions)) {
		if (exclude.includes(id)) continue;
		const box = boxOf(p, size);
		for (const [a, b] of segmentsOf(points)) if (segmentHitsBox(a, b, box)) hits += 1;
	}
	return hits;
};
