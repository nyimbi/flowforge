import type { WorkflowDef, WorkflowStateKind } from "./types.js";

/**
 * Flowchart shapes. Standard flowchart notation: a rectangle is a step, a
 * diamond is a decision (a state with more than one way out), a pill is a
 * start or end point, a thick bar is a fork or join, a rounded box is a wait
 * on an external event, and a double border is a call into another workflow.
 */
export type FlowchartShape =
	| "process"
	| "decision"
	| "terminal"
	| "parallel"
	| "event"
	| "subprocess";

const KIND_SHAPE: Record<WorkflowStateKind, FlowchartShape> = {
	manual_review: "process",
	automatic: "process",
	parallel_fork: "parallel",
	parallel_join: "parallel",
	timer: "event",
	signal_wait: "event",
	subworkflow: "subprocess",
	terminal_success: "terminal",
	terminal_fail: "terminal",
};

export const flowchartShape = (
	wf: WorkflowDef,
	stateId: string,
	kind: WorkflowStateKind,
): FlowchartShape => {
	const outgoing = wf.transitions.filter((t) => t.from === stateId).length;
	const isTerminal = kind === "terminal_success" || kind === "terminal_fail";
	if (!isTerminal && outgoing >= 2) return "decision";
	return KIND_SHAPE[kind];
};

export interface FlowchartPosition {
	x: number;
	y: number;
}

export const FLOWCHART_COLUMN_WIDTH = 240;
export const FLOWCHART_ROW_HEIGHT = 140;
const ORIGIN = 80;

/**
 * Lays states out in rows by distance from the initial state (breadth-first),
 * so the flow reads top to bottom. States that cannot be reached from the start
 * go in a final row. Within a row, states keep their declaration order. This
 * is a layered layout, not a crossing-minimising one: it is predictable, and it
 * is enough for the workflows the DSL produces.
 */
export const layoutFlowchart = (wf: WorkflowDef): Record<string, FlowchartPosition> => {
	const depth = new Map<string, number>();
	if (wf.initial_state && wf.states.some((s) => s.id === wf.initial_state)) {
		depth.set(wf.initial_state, 0);
		const queue = [wf.initial_state];
		while (queue.length > 0) {
			const current = queue.shift() as string;
			const d = depth.get(current) as number;
			for (const t of wf.transitions) {
				if (t.from !== current || depth.has(t.to)) continue;
				depth.set(t.to, d + 1);
				queue.push(t.to);
			}
		}
	}
	const unreachedRow = depth.size === 0 ? 0 : Math.max(...depth.values()) + 1;

	const rows = new Map<number, string[]>();
	for (const state of wf.states) {
		const row = depth.get(state.id) ?? unreachedRow;
		const bucket = rows.get(row) ?? [];
		bucket.push(state.id);
		rows.set(row, bucket);
	}

	const positions: Record<string, FlowchartPosition> = {};
	for (const [row, ids] of rows) {
		ids.forEach((id, column) => {
			positions[id] = {
				x: ORIGIN + column * FLOWCHART_COLUMN_WIDTH,
				y: ORIGIN + row * FLOWCHART_ROW_HEIGHT,
			};
		});
	}
	return positions;
};

/**
 * A transition that points back up the layout (a loop or reject path). Such
 * edges would run straight over the forward edge between the same two nodes,
 * so they are routed around the side of the nodes instead.
 */
export const isBackEdge = (
	positions: Record<string, FlowchartPosition>,
	from: string,
	to: string,
): boolean => {
	const source = positions[from];
	const target = positions[to];
	if (!source || !target) return false;
	return target.y <= source.y;
};

/**
 * Which side a back-edge leaves from. It takes the side of the source that faces
 * away from the target's column, so the route runs past the nodes at the ends of
 * its row instead of through the row between them.
 */
export const backEdgeSide = (
	positions: Record<string, FlowchartPosition>,
	from: string,
	to: string,
): "left" | "right" => {
	const source = positions[from];
	const target = positions[to];
	if (!source || !target) return "left";
	return source.x > target.x ? "right" : "left";
};
