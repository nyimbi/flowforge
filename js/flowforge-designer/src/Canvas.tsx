import { useMemo, type JSX } from "react";
import ReactFlow, {
	Background,
	Controls,
	type Edge,
	type Node,
	type NodeMouseHandler,
} from "reactflow";

import "reactflow/dist/style.css";

import type { DesignerStore } from "./store.js";
import type { WorkflowState, WorkflowTransition } from "./types.js";

// audit-2026 JS-05: kinds aligned with the canonical Python DSL union.
const STATE_COLORS: Record<WorkflowState["kind"], string> = {
	manual_review: "var(--ff-designer-state-manual-review, #7c3aed)",
	automatic: "var(--ff-designer-state-automatic, #2563eb)",
	parallel_fork: "var(--ff-designer-state-parallel-fork, #0ea5e9)",
	parallel_join: "var(--ff-designer-state-parallel-join, #0e7490)",
	timer: "var(--ff-designer-state-timer, #0891b2)",
	signal_wait: "var(--ff-designer-state-signal-wait, #a16207)",
	subworkflow: "var(--ff-designer-state-subworkflow, #475569)",
	terminal_success: "var(--ff-designer-state-terminal-success, #16a34a)",
	terminal_fail: "var(--ff-designer-state-terminal-fail, #dc2626)",
	parallel_map: "var(--ff-designer-state-parallel, #0891b2)",
	hibernate: "var(--ff-designer-state-hibernate, #6b7280)",
};

const layoutPosition = (index: number): { x: number; y: number } => ({
	x: 80 + (index % 4) * 220,
	y: 80 + Math.floor(index / 4) * 140,
});

const toNode = (state: WorkflowState, index: number): Node => ({
	id: state.id,
	position: layoutPosition(index),
	data: { label: state.name || state.id, kind: state.kind },
	style: {
		borderRadius: 8,
		padding: 12,
		border: `2px solid ${STATE_COLORS[state.kind]}`,
		background: "var(--ff-designer-node-bg, #ffffff)",
		color: "var(--ff-designer-node-fg, #172033)",
		fontSize: 12,
		minWidth: 140,
	},
	type: "default",
});

const toEdge = (t: WorkflowTransition): Edge => ({
	id: t.id,
	source: t.from,
	target: t.to,
	label: t.event,
	labelStyle: { fontSize: 11, fill: "var(--ff-designer-edge-label, #374151)" },
	style: { stroke: "var(--ff-designer-edge, #6b7280)" },
	animated: false,
});

export interface CanvasProps {
	store: DesignerStore;
	/** When true, render the reactflow shell. Tests pass false to skip the
	 * canvas because reactflow needs a measured DOM. */
	withReactFlow?: boolean;
}

export const Canvas = ({ store, withReactFlow = true }: CanvasProps): JSX.Element => {
	const workflow = store((s) => s.workflow);
	const select = store((s) => s.select);

	const nodes = useMemo(() => workflow.states.map(toNode), [workflow.states]);
	const edges = useMemo(() => workflow.transitions.map(toEdge), [workflow.transitions]);

	const onNodeClick: NodeMouseHandler = (_event, node) => {
		select({ kind: "state", id: node.id });
	};
	const onEdgeClick = (_event: React.MouseEvent, edge: Edge): void => {
		select({ kind: "transition", id: edge.id });
	};

	if (!withReactFlow) {
		// Fallback rendering used in unit tests where reactflow's measurement
		// path explodes under happy-dom. Renders the same data so click +
		// commit assertions still hold.
		return (
			<div data-testid="ff-canvas" role="region" aria-label="Workflow canvas">
				<ul>
					{workflow.states.map((s) => (
						<li
							key={s.id}
							data-testid={`canvas-state-${s.id}`}
							onClick={() => select({ kind: "state", id: s.id })}
						>
							{s.name} ({s.kind})
						</li>
					))}
				</ul>
				<ul>
					{workflow.transitions.map((t) => (
						<li
							key={t.id}
							data-testid={`canvas-transition-${t.id}`}
							onClick={() => select({ kind: "transition", id: t.id })}
						>
							{t.from} → {t.to}: {t.event}
						</li>
					))}
				</ul>
			</div>
		);
	}

	return (
		<div
			data-testid="ff-canvas"
			role="region"
			aria-label="Workflow canvas"
			style={{ width: "100%", height: "100%" }}
		>
			<ReactFlow
				nodes={nodes}
				edges={edges}
				onNodeClick={onNodeClick}
				onEdgeClick={onEdgeClick}
				fitView
				proOptions={{ hideAttribution: true }}
			>
				<Background />
				<Controls />
			</ReactFlow>
		</div>
	);
};
