import type { JSX } from "react";
import {
	BaseEdge,
	EdgeLabelRenderer,
	getBezierPath,
	getSmoothStepPath,
	type EdgeProps,
} from "reactflow";

/**
 * Edge with its event label drawn in the HTML label layer, which sits above the
 * nodes. ReactFlow's own edge labels are SVG text under the nodes, so a label
 * crossing a node was hidden. A back-edge passes `pathOptions.offset` and gets a
 * smoothstep path; any other edge gets a bezier path.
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
}: EdgeProps): JSX.Element => {
	const offset = (pathOptions as { offset?: number } | undefined)?.offset;
	const geometry = {
		sourceX,
		sourceY,
		targetX,
		targetY,
		sourcePosition,
		targetPosition,
	};
	const [path, labelX, labelY] =
		offset === undefined
			? getBezierPath(geometry)
			: getSmoothStepPath({ ...geometry, borderRadius: 0, offset });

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
