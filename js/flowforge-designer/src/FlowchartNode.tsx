import { Handle, Position, type NodeProps } from "reactflow";
import type { JSX } from "react";

import { BACK_EDGE_SLOTS, type FlowchartShape } from "./flowchart.js";

export interface FlowchartNodeData {
	label: string;
	shape: FlowchartShape;
	color: string;
	selected?: boolean;
}

export const FLOWCHART_NODE_WIDTH = 180;
export const FLOWCHART_NODE_HEIGHT = 72;
const WIDTH = FLOWCHART_NODE_WIDTH;
const HEIGHT = FLOWCHART_NODE_HEIGHT;

const outline = (shape: FlowchartShape): { points?: string; rx?: number; double?: boolean; parallel?: boolean } => {
	switch (shape) {
		case "decision":
			return { points: `${WIDTH / 2},2 ${WIDTH - 2},${HEIGHT / 2} ${WIDTH / 2},${HEIGHT - 2} 2,${HEIGHT / 2}` };
		case "terminal":
			return { rx: HEIGHT / 2 };
		case "event":
			return { rx: 18 };
		case "subprocess":
			return { rx: 6, double: true };
		case "parallel":
			return { rx: 3, parallel: true };
		default:
			return { rx: 6 };
	}
};

/**
 * Draws a state with flowchart notation, so the canvas reads like a process
 * diagram. Handles let ReactFlow attach edges on the top and bottom.
 */
export const FlowchartNode = ({ data, selected }: NodeProps<FlowchartNodeData>): JSX.Element => {
	const shape = outline(data.shape);
	const stroke = data.color;
	const strokeWidth = selected ? 3 : 2;
	return (
		<div data-testid={`flowchart-node-${data.shape}`} style={{ position: "relative", width: WIDTH, height: HEIGHT }}>
			<Handle id={HANDLE.in} type="target" position={Position.Top} />
			{SIDE_HANDLES}
			<svg width={WIDTH} height={HEIGHT} style={{ position: "absolute", inset: 0 }} aria-hidden="true">
				{shape.points ? (
					<polygon points={shape.points} fill="var(--ff-designer-node-bg, #ffffff)" stroke={stroke} strokeWidth={strokeWidth} />
				) : shape.parallel ? (
					<rect x={2} y={HEIGHT / 2 - 6} width={WIDTH - 4} height={12} rx={shape.rx} fill={stroke} />
				) : (
					<>
						<rect x={2} y={2} width={WIDTH - 4} height={HEIGHT - 4} rx={shape.rx} fill="var(--ff-designer-node-bg, #ffffff)" stroke={stroke} strokeWidth={strokeWidth} />
						{shape.double ? (
							<rect x={8} y={8} width={WIDTH - 16} height={HEIGHT - 16} rx={shape.rx} fill="none" stroke={stroke} strokeWidth={1} />
						) : null}
					</>
				)}
			</svg>
			{shape.parallel ? null : (
				<div
					style={{
						position: "absolute",
						inset: 0,
						display: "grid",
						placeItems: "center",
						padding: "0 18px",
						fontSize: 12,
						textAlign: "center",
						color: "var(--ff-designer-node-fg, #172033)",
						pointerEvents: "none",
					}}
				>
					{data.label}
				</div>
			)}
			<Handle id={HANDLE.out} type="source" position={Position.Bottom} />
		</div>
	);
};

export const flowchartNodeTypes = { flowchart: FlowchartNode };

/** Vertical positions of the back-edge slots on a node side, in percent of its height. */
const SLOT_TOP = Array.from({ length: BACK_EDGE_SLOTS }, (_, i) =>
	Math.round(((i + 1) / (BACK_EDGE_SLOTS + 1)) * 100),
);

export const backHandle = (side: "left" | "right", direction: "in" | "out", slot: number): string =>
	`fc-back-${side}-${direction}-${slot}`;

const SIDE_HANDLES = (["left", "right"] as const).flatMap((side) =>
	(["in", "out"] as const).flatMap((direction) =>
		SLOT_TOP.map((top, slot) => (
			<Handle
				key={backHandle(side, direction, slot)}
				id={backHandle(side, direction, slot)}
				type={direction === "in" ? "target" : "source"}
				position={side === "left" ? Position.Left : Position.Right}
				style={{ top: `${top}%` }}
			/>
		)),
	),
);

/** Handle ids. Forward edges use top and bottom; back-edges use the left side. */
export const HANDLE = {
	in: "fc-in",
	out: "fc-out",
} as const;
