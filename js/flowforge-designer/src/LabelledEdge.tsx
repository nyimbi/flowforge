import type { JSX } from "react";
import {
	BaseEdge,
	EdgeLabelRenderer,
	getBezierPath,
	getSmoothStepPath,
	type EdgeProps,
} from "reactflow";

import { polylinePath, polylinePointAt, type Point } from "./routing.js";

const LABEL_POSITION = 0.25;

/**
 * Edge with its event label drawn in the HTML label layer, which sits above the
 * nodes. ReactFlow's own edge labels are SVG text under the nodes, so a label
 * crossing a node was hidden. An edge with `data.points` follows that polyline.
 * Otherwise a back-edge passes `pathOptions.offset` and gets a smoothstep path,
 * and any other edge gets a bezier path.
 */
export const LabelledEdge = ({
	id,
	sourceX,
	sourceY,
	targetX,
	targetY,
	sourcePosition,
	targetPosition,
	label,
	markerEnd,
	style,
	selected,
	pathOptions,
	data,
}: EdgeProps): JSX.Element => {
	const offset = (pathOptions as { offset?: number } | undefined)?.offset;
	const points = (data as { points?: Point[] } | undefined)?.points;
	const geometry = {
		sourceX,
		sourceY,
		targetX,
		targetY,
		sourcePosition,
		targetPosition,
	};
	let path: string;
	let labelX: number;
	let labelY: number;
	if (points && points.length >= 2) {
		path = polylinePath(points);
		// A quarter of the way along from the source. Measured from each edge's own source,
		// the two edges between an adjacent pair land about 20px apart, not on one line.
		({ x: labelX, y: labelY } = polylinePointAt(points, LABEL_POSITION));
	} else if (offset === undefined) {
		[path, labelX, labelY] = getBezierPath(geometry);
	} else {
		[path, labelX, labelY] = getSmoothStepPath({ ...geometry, borderRadius: 0, offset });
	}

	return (
		<>
			<BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} />
			{label ? (
				<EdgeLabelRenderer>
					<div
						className="nodrag nopan"
						style={{
							position: "absolute",
							// Above the edge paths and the nodes. The label container has no
							// stacking context of its own, so this z-index applies in the viewport.
							zIndex: 1000,
							transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
							pointerEvents: "none",
							padding: "1px 4px",
							borderRadius: 3,
							background: "#ffffff",
							fontSize: 11,
							fontWeight: selected ? 600 : 400,
							color: selected ? "#1d4ed8" : "#374151",
						}}
					>
						{label}
					</div>
				</EdgeLabelRenderer>
			) : null}
		</>
	);
};

export const labelledEdgeTypes = { labelled: LabelledEdge };
