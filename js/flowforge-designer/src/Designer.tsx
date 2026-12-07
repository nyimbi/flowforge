import {
	useCallback,
	useEffect,
	useMemo,
	useRef,
	useState,
	type CSSProperties,
	type JSX,
} from "react";
import ReactFlow, {
	Background,
	ConnectionMode,
	Controls,
	MarkerType,
	type Connection,
	type Edge,
	type EdgeChange,
	type Node,
	type NodeChange,
	type NodeMouseHandler,
	type OnSelectionChangeParams,
	type ReactFlowInstance,
} from "reactflow";
import { useStore } from "zustand";

import "reactflow/dist/style.css";

import { DiffViewer } from "./DiffViewer.js";
import { VersioningPanel } from "./VersioningPanel.js";
import { RuntimeOverview } from "./RuntimeOverview.js";
import { mapKey } from "./modeller/keyboard.js";
import { permissionsForRole, type RolePermissions } from "./roles.js";
import { fetchOverviewSummary } from "./runtimeSummary.js";
import { revertEntry } from "./diff.js";
import { FormBuilder } from "./FormBuilder.js";
import { PropertyPanel } from "./PropertyPanel.js";
import { SimulationPanel, type SimulationSummary } from "./SimulationPanel.js";
import {
	DEFAULT_NODE_PALETTE,
	createDesignerStore,
	normalizeNodePalette,
	safeRedo,
	safeUndo,
	type BuiltInNodePaletteType,
	type CanvasPosition,
	type DesignerStore,
	type NodePaletteItem,
	type NodePaletteType,
} from "./store.js";
import type {
	FormSpec,
	ValidationIssue,
	WorkflowDef,
	WorkflowState,
	WorkflowTransition,
} from "./types.js";
import { validateWorkflow } from "./validation.js";
import { labelledEdgeTypes } from "./LabelledEdge.js";
import { routeLayered, routeObstacleAware, type Point, type RouteStrategy } from "./routing.js";
import { flowchartShape, layoutFlowchart } from "./flowchart.js";
import { FLOWCHART_NODE_HEIGHT, FLOWCHART_NODE_WIDTH, flowchartNodeTypes } from "./FlowchartNode.js";

export type DesignerTab = "canvas" | "form" | "validation" | "simulation" | "diff" | "overview";

/**
 * What the signed-in role may do in this designer. The host decides the role and
 * passes the flags; the designer only hides or disables the matching controls.
 * Every flag defaults to allowed. The host must still enforce these on save.
 */
export interface DesignerPermissions {
	/** Change the workflow or form. False behaves like `readOnly`. */
	edit?: boolean;
	/** Bump the workflow version from the diff tab. */
	manageVersions?: boolean;
	/** Run simulations and scenarios. */
	simulate?: boolean;
}

/**
 * Runtime figures for the overview tab. The host supplies them, usually through
 * `fetchOverviewSummary`. `scope` says what the counts cover. A field that the
 * source does not report is null and is shown as "not reported", never as zero.
 */
export interface WorkflowRuntimeSummary {
	scope: "workflow" | "tenant";
	activeInstances: number | null;
	failedFires: number | null;
	pendingTimers: number | null;
	/** Instances per state id. Null when the source does not break counts down by state. */
	instancesByState: Record<string, number> | null;
	/** When the host last refreshed these figures, as an ISO 8601 string. */
	asOf: string;
}

export interface DesignerProps {
	workflow?: WorkflowDef;
	/**
	 * View-only mode for roles that may read but not change a workflow. Disables
	 * form controls, canvas dragging and connecting, and editing shortcuts. The
	 * host still enforces permissions on save; this only shapes the UI.
	 */
	readOnly?: boolean;
	/** Role-based limits. See DesignerPermissions. */
	permissions?: DesignerPermissions;
	/** Name of the signed-in role. Resolved through `roles`; unknown roles are viewers. */
	role?: string;
	/** Role name to permissions, supplied by the host. See permissionsForRole. */
	roles?: RolePermissions;
	/** Runtime figures for the overview tab. Takes precedence over `runtime`. */
	runtimeSummary?: WorkflowRuntimeSummary;
	/**
	 * Fetch the overview from the host when the overview tab opens. Pass `workflowKey`
	 * to scope the figures to one workflow. `fetch` defaults to the global fetch.
	 */
	versioningApi?: import("./VersioningPanel.js").VersioningApi;
	runtime?: {
		baseUrl: string;
		workflowKey?: string;
		fetch?: typeof fetch;
	};
	form?: FormSpec | null;
	/**
	 * Host-provided node palette extensions. Defaults are included unless
	 * `includeDefaultNodePalette` is false. Items with the same `type`
	 * replace the default item for that type.
	 */
	nodePalette?: readonly DesignerNodePaletteItem[];
	includeDefaultNodePalette?: boolean;
	/** Optional second workflow used by the diff tab. */
	compareTo?: WorkflowDef;
	/** Inject an external store; useful for tests and host apps that need to
	 * subscribe to designer state changes. */
	store?: DesignerStore;
	/** Skip reactflow's measured DOM render (used by tests). */
	withReactFlow?: boolean;
	/** Initial tab. Defaults to canvas. */
	initialTab?: DesignerTab;
	/** Optional host class hook for skinning. */
	className?: string;
	/** Optional host style hook, commonly used for CSS custom properties. */
	style?: CSSProperties;
}

type FlowNodeData = {
	label: string;
	kind: WorkflowState["kind"];
};

type FlowEdgeData = {
	event: string;
	/** Orthogonal route in flowchart layout. Absent in free layout. */
	points?: Point[];
};

export interface DesignerNodePaletteItem extends NodePaletteItem {
	icon?: JSX.Element;
}

const PALETTE_MIME = "application/x-flowforge-node";

export type CanvasLayoutMode = "free" | "flowchart";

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

const BUILT_IN_PALETTE_ICONS: Record<BuiltInNodePaletteType, JSX.Element> = {
	state: (
		<svg viewBox="0 0 20 20" aria-hidden="true" width="18" height="18">
			<circle cx="10" cy="10" r="6" fill="none" stroke="currentColor" strokeWidth="2" />
		</svg>
	),
	transition: (
		<svg viewBox="0 0 20 20" aria-hidden="true" width="18" height="18">
			<path
				d="M4 10h10M10 6l4 4-4 4"
				fill="none"
				stroke="currentColor"
				strokeLinecap="round"
				strokeLinejoin="round"
				strokeWidth="2"
			/>
		</svg>
	),
	task: (
		<svg viewBox="0 0 20 20" aria-hidden="true" width="18" height="18">
			<rect x="4" y="4" width="12" height="12" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
			<path
				d="M7 10l2 2 4-5"
				fill="none"
				stroke="currentColor"
				strokeLinecap="round"
				strokeLinejoin="round"
				strokeWidth="2"
			/>
		</svg>
	),
	gate: (
		<svg viewBox="0 0 20 20" aria-hidden="true" width="18" height="18">
			<path d="M10 3l7 7-7 7-7-7 7-7z" fill="none" stroke="currentColor" strokeWidth="2" />
		</svg>
	),
};

const CUSTOM_PALETTE_ICON = (
	<svg viewBox="0 0 20 20" aria-hidden="true" width="18" height="18">
		<rect x="4" y="4" width="12" height="12" rx="3" fill="none" stroke="currentColor" strokeWidth="2" />
		<path d="M10 7v6M7 10h6" fill="none" stroke="currentColor" strokeLinecap="round" strokeWidth="2" />
	</svg>
);

const isBuiltInNodePaletteType = (type: string): type is BuiltInNodePaletteType =>
	(DEFAULT_NODE_PALETTE as readonly NodePaletteItem[]).some((item) => item.type === type);

const nodePaletteIcon = (item: DesignerNodePaletteItem): JSX.Element =>
	item.icon ??
	(isBuiltInNodePaletteType(item.type)
		? BUILT_IN_PALETTE_ICONS[item.type]
		: CUSTOM_PALETTE_ICON);

const normalizeDesignerNodePalette = (
	items: readonly DesignerNodePaletteItem[] = [],
	includeDefaultNodePalette = true,
): DesignerNodePaletteItem[] => {
	const iconByType = new Map(items.map((item) => [item.type, item.icon]));
	return normalizeNodePalette(items, { includeDefaultNodePalette }).map((item) => ({
		...item,
		icon: iconByType.get(item.type),
	}));
};

const storeNodePalette = (
	items: readonly DesignerNodePaletteItem[] = [],
): NodePaletteItem[] =>
	items.map(({ icon: _icon, ...item }) => item);

const hasNodePaletteType = (
	items: readonly DesignerNodePaletteItem[],
	type: string,
): type is NodePaletteType => items.some((item) => item.type === type);

const layoutPosition = (index: number): CanvasPosition => ({
	x: 80 + (index % 4) * 220,
	y: 80 + Math.floor(index / 4) * 140,
});

const toNode = (
	state: WorkflowState,
	index: number,
	position: CanvasPosition | undefined,
	selected: boolean,
): Node<FlowNodeData> => ({
	id: state.id,
	position: position ?? layoutPosition(index),
	data: { label: state.name || state.id, kind: state.kind },
	selected,
	style: {
		borderRadius: 8,
		padding: 12,
		border: `2px solid ${STATE_COLORS[state.kind]}`,
		background: "var(--ff-designer-node-bg, #ffffff)",
		color: "var(--ff-designer-node-fg, #172033)",
		fontSize: 12,
		minWidth: 140,
		boxShadow: selected
			? "0 0 0 4px var(--ff-designer-node-selected, rgba(37, 99, 235, 0.18))"
			: "0 1px 2px rgba(15, 23, 42, 0.08)",
	},
	type: "default",
});

const toEdge = (transition: WorkflowTransition, selected: boolean): Edge<FlowEdgeData> => ({
	id: transition.id,
	type: "labelled",
	source: transition.from,
	target: transition.to,
	label: transition.event,
	// The accessible name must match the visible label, or assistive tech announces
	// something the sighted user does not see.
	ariaLabel: transition.event,
	data: { event: transition.event },
	selected,
	labelStyle: { fontSize: 11, fill: "var(--ff-designer-edge-label, #374151)" },
	style: {
		stroke: selected
			? "var(--ff-designer-edge-selected, #2563eb)"
			: "var(--ff-designer-edge, #6b7280)",
		strokeWidth: selected ? 2.5 : 1.5,
	},
	markerEnd: { type: MarkerType.ArrowClosed },
	animated: Boolean(transition.guard),
});

const nextTransitionId = (transitions: WorkflowTransition[]): string => {
	const used = new Set(transitions.map((transition) => transition.id));
	let index = transitions.length + 1;
	let id = `transition_${index}`;
	while (used.has(id)) {
		index += 1;
		id = `transition_${index}`;
	}
	return id;
};

const inputTarget = (target: EventTarget | null): target is HTMLElement =>
	target instanceof HTMLElement;

const isEditableKeyTarget = (target: EventTarget | null): boolean => {
	if (!inputTarget(target)) return false;
	const tag = target.tagName.toLowerCase();
	return tag === "input" || tag === "textarea" || tag === "select" || target.isContentEditable;
};

const issueTargetNodeId = (
	issue: ValidationIssue,
	workflow: WorkflowDef,
): string | null => {
	const stateIds = new Set(workflow.states.map((state) => state.id));
	const [kind, id, property] = issue.path.split("/");

	if (kind === "states" && id && stateIds.has(id)) {
		return id;
	}
	if (issue.path === "initial_state" && stateIds.has(workflow.initial_state)) {
		return workflow.initial_state;
	}
	if (kind === "terminal_states" && id && stateIds.has(id)) {
		return id;
	}
	if (kind !== "transitions" || !id) {
		return null;
	}

	const transition = workflow.transitions.find((candidate) => candidate.id === id);
	if (!transition) return null;
	if (property === "from" && stateIds.has(transition.from)) return transition.from;
	if (property === "to" && stateIds.has(transition.to)) return transition.to;
	if (stateIds.has(transition.from)) return transition.from;
	if (stateIds.has(transition.to)) return transition.to;
	return null;
};

interface NodePaletteProps {
	items: readonly DesignerNodePaletteItem[];
	onAddNode: (type: NodePaletteType, position?: CanvasPosition) => void;
}

const NodePalette = ({ items, onAddNode }: NodePaletteProps): JSX.Element => (
	<aside
		data-testid="node-palette"
		aria-label="Node palette"
		className="ff-designer__node-palette"
		style={{
			borderRight: "1px solid var(--ff-designer-border, #e5e7eb)",
			padding: 12,
			background: "var(--ff-designer-panel-bg, #f8fafc)",
			display: "grid",
			alignContent: "start",
			gap: 8,
		}}
	>
		{items.map((item) => (
			<button
				key={item.type}
				type="button"
				draggable
				className="ff-designer__node-palette-item"
				data-testid={`palette-node-${item.type}`}
				aria-label={item.label}
				title={item.description ? `${item.label}: ${item.description}` : item.label}
				onClick={() => onAddNode(item.type)}
				onDragStart={(event) => {
					event.dataTransfer.effectAllowed = "copy";
					event.dataTransfer.setData(PALETTE_MIME, item.type);
					event.dataTransfer.setData("text/plain", item.type);
				}}
				style={{
					display: "grid",
					gridTemplateColumns: "24px minmax(0, 1fr)",
					alignItems: "center",
					gap: 8,
					width: "100%",
					minHeight: 40,
					border: "1px solid var(--ff-designer-border, #d1d5db)",
					borderRadius: 8,
					background: "var(--ff-designer-button-bg, #ffffff)",
					color: "var(--ff-designer-button-fg, #172033)",
					cursor: "grab",
					font: "inherit",
					textAlign: "left",
					padding: "8px 10px",
				}}
			>
				<span aria-hidden="true" style={{ display: "inline-flex" }}>
					{nodePaletteIcon(item)}
				</span>
				<span>{item.title}</span>
			</button>
		))}
	</aside>
);

interface EmptyCanvasStateProps {
	onAddState: () => void;
	onLoadTemplate: () => void;
}

const EmptyCanvasState = ({ onAddState, onLoadTemplate }: EmptyCanvasStateProps): JSX.Element => (
	<div
		data-testid="canvas-empty-state"
		className="ff-designer__canvas-empty"
		style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}
	>
		<div style={{ display: "grid", justifyItems: "center", gap: 10, color: "var(--ff-designer-muted, #475569)", pointerEvents: "auto", maxWidth: 380, textAlign: "center" }}>
			<svg viewBox="0 0 56 56" width="56" height="56" aria-hidden="true" style={{ color: "var(--ff-designer-accent, #2563eb)" }}>
				<circle cx="14" cy="16" r="6" fill="none" stroke="currentColor" strokeWidth="3" />
				<circle cx="42" cy="16" r="6" fill="none" stroke="currentColor" strokeWidth="3" />
				<circle cx="28" cy="40" r="6" fill="none" stroke="currentColor" strokeWidth="3" />
				<path d="M20 16h16M18 21l7 13M38 21l-7 13" fill="none" stroke="currentColor" strokeLinecap="round" strokeWidth="3" />
			</svg>
			<p style={{ margin: 0, fontWeight: 600 }}>Add your first state</p>
			<p style={{ margin: 0, fontSize: 12 }}>Drag a node from the palette, add a state, or load a starter workflow template.</p>
			<div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "center" }}>
				<button type="button" data-testid="canvas-empty-add-state" onClick={onAddState} style={{ border: "1px solid var(--ff-designer-accent, #2563eb)", borderRadius: 8, background: "var(--ff-designer-accent, #2563eb)", color: "white", cursor: "pointer", font: "inherit", padding: "8px 12px" }}>Add state</button>
				<button type="button" data-testid="canvas-empty-load-template" onClick={onLoadTemplate} style={{ border: "1px solid var(--ff-designer-border, #d1d5db)", borderRadius: 8, background: "#fff", color: "#172033", cursor: "pointer", font: "inherit", padding: "8px 12px" }}>Load starter template</button>
			</div>
			<p style={{ margin: 0, fontSize: 11, color: "#64748b" }}>Tip: Cmd/Ctrl+K commands · Drag to connect · Del removes selection</p>
		</div>
	</div>
);

interface EditableCanvasProps {
	store: DesignerStore;
	readOnly: boolean;
	withReactFlow: boolean;
	nodePalette: readonly DesignerNodePaletteItem[];
	selectedNodeIds: string[];
	selectedTransitionIds: string[];
	focusNodeId: string | null;
	onFocusHandled: () => void;
	onAddNode: (type: NodePaletteType, position?: CanvasPosition) => void;
	onSelectedNodeIdsChange: (ids: string[]) => void;
	onSelectedTransitionIdsChange: (ids: string[]) => void;
	connectingFrom: string | null;
	onConnectComplete: (source: string, target: string) => void;
	validationIssues: ValidationIssue[];
}

const EditableCanvas = ({
	store,
	readOnly,
	withReactFlow,
	nodePalette,
	selectedNodeIds,
	selectedTransitionIds,
	focusNodeId,
	onFocusHandled,
	onAddNode,
	onSelectedNodeIdsChange,
	onSelectedTransitionIdsChange,
	connectingFrom,
	onConnectComplete,
	validationIssues,
}: EditableCanvasProps): JSX.Element => {
	const wrapperRef = useRef<HTMLDivElement | null>(null);
	const [layoutMode, setLayoutMode] = useState<CanvasLayoutMode>("free");
	const [routeStrategy, setRouteStrategy] = useState<RouteStrategy>("obstacle");
	const [reactFlowInstance, setReactFlowInstance] =
		useState<ReactFlowInstance<FlowNodeData, FlowEdgeData> | null>(null);
	// Changing layout moves every node, so the viewport must be refitted or the
	// new layout can sit outside the visible area.
	useEffect(() => {
		if (!reactFlowInstance) return undefined;
		// Wait a frame so ReactFlow has applied the new node positions before fitting.
		const frame = requestAnimationFrame(() => reactFlowInstance.fitView({ padding: 0.2 }));
		return () => cancelAnimationFrame(frame);
	}, [layoutMode, reactFlowInstance]);
	const workflow = store((s) => s.workflow);
	const nodeMeta = store((s) => s.nodes);
	const select = store((s) => s.select);
	const updateNodePosition = store((s) => s.updateNodePosition);
	const removeElements = store((s) => s.removeElements);
	const addTransition = store((s) => s.addTransition);

	const selectedNodeSet = useMemo(() => new Set(selectedNodeIds), [selectedNodeIds]);
	const selectedTransitionSet = useMemo(
		() => new Set(selectedTransitionIds),
		[selectedTransitionIds],
	);

	const issuesByNode = useMemo(() => {
		const map = new Map<string, ValidationIssue[]>();
		for (const issue of validationIssues) {
			const nodeId = issueTargetNodeId(issue, workflow);
			if (!nodeId) continue;
			const arr = map.get(nodeId) ?? [];
			arr.push(issue);
			map.set(nodeId, arr);
		}
		return map;
	}, [validationIssues, workflow]);

	const nodes = useMemo(
		() =>
			workflow.states.map((state, index) => {
				const base = toNode(state, index, nodeMeta[state.id]?.position, selectedNodeSet.has(state.id));
				const issues = issuesByNode.get(state.id) ?? [];
				const err = issues.filter((i) => i.severity === "error").length;
				const warn = issues.filter((i) => i.severity === "warning").length;
				if (issues.length === 0) return base;
				return {
					...base,
					data: { ...base.data, label: `${base.data.label} ${err > 0 ? `⛔${err}` : ""}${warn > 0 ? ` ⚠${warn}` : ""}`.trim() },
					style: { ...base.style, borderColor: err > 0 ? "#dc2626" : "#d97706", boxShadow: "0 0 0 3px rgba(220,38,38,0.12)" },
				};
			}),
		[issuesByNode, nodeMeta, selectedNodeSet, workflow.states],
	);
	// Flowchart mode is a view: positions come from layoutFlowchart and dragging is
	// off, so the saved free-layout positions in the store are never overwritten.
	const displayNodes = useMemo(() => {
		if (layoutMode === "free") return nodes;
		const positions = layoutFlowchart(workflow);
		return nodes.map((node, index) => {
			const state = workflow.states[index];
			return {
				...node,
				type: "flowchart",
				position: positions[node.id] ?? node.position,
				// Declared sizes let fitView compute bounds before ReactFlow measures the DOM.
				width: FLOWCHART_NODE_WIDTH,
				height: FLOWCHART_NODE_HEIGHT,
				draggable: false,
				style: undefined,
				data: {
					label: node.data.label,
					shape: flowchartShape(workflow, state.id, state.kind),
					color: STATE_COLORS[state.kind],
					selected: node.selected,
				},
			};
		});
	}, [layoutMode, nodes, workflow]);
	const edges = useMemo(
		() =>
			workflow.transitions.map((transition) =>
				toEdge(transition, selectedTransitionSet.has(transition.id)),
			),
		[selectedTransitionSet, workflow.transitions],
	);
	// In flowchart layout each edge follows an orthogonal route chosen by the active
	// strategy. Obstacle-aware routes avoid nodes and other routes. Layered routes
	// send long edges through a corridor past the last column.
	const displayEdges = useMemo(() => {
		if (layoutMode === "free") return edges;
		const positions = layoutFlowchart(workflow);
		const size = { width: FLOWCHART_NODE_WIDTH, height: FLOWCHART_NODE_HEIGHT };
		const plan =
			routeStrategy === "layered"
				? routeLayered(positions, workflow.transitions, size)
				: routeObstacleAware(positions, workflow.transitions, size);
		return edges.map((edge) => ({ ...edge, data: { ...edge.data, points: plan[edge.id] } }));
	}, [edges, layoutMode, routeStrategy, workflow]);

	const syncSelection = useCallback(
		(nextNodeIds: string[], nextTransitionIds: string[]): void => {
			onSelectedNodeIdsChange(nextNodeIds);
			onSelectedTransitionIdsChange(nextTransitionIds);
			if (connectingFrom && nextNodeIds.length === 1 && nextNodeIds[0] !== connectingFrom) {
				onConnectComplete(connectingFrom, nextNodeIds[0]);
			}
			if (nextNodeIds.length === 1 && nextTransitionIds.length === 0) {
				select({ kind: "state", id: nextNodeIds[0] });
			} else if (nextTransitionIds.length === 1 && nextNodeIds.length === 0) {
				select({ kind: "transition", id: nextTransitionIds[0] });
			} else {
				select({ kind: "none" });
			}
		},
		[connectingFrom, onConnectComplete, onSelectedNodeIdsChange, onSelectedTransitionIdsChange, select],
	);

	const onNodeClick: NodeMouseHandler = (_event, node) => {
		syncSelection([node.id], []);
	};
	const onEdgeClick = (_event: React.MouseEvent, edge: Edge<FlowEdgeData>): void => {
		syncSelection([], [edge.id]);
	};

	const onNodesChange = useCallback(
		(changes: NodeChange[]): void => {
			const removed: string[] = [];
			let nextSelected: Set<string> | null = null;
			for (const change of changes) {
				if (change.type === "position" && change.position) {
					updateNodePosition(change.id, change.position);
				}
				if (change.type === "remove") {
					removed.push(change.id);
				}
				if (change.type === "select") {
					nextSelected = nextSelected ?? new Set(selectedNodeIds);
					if (change.selected) {
						nextSelected.add(change.id);
					} else {
						nextSelected.delete(change.id);
					}
				}
			}

			if (removed.length > 0) {
				removeElements({ stateIds: removed });
				onSelectedNodeIdsChange(selectedNodeIds.filter((id) => !removed.includes(id)));
			}
			if (nextSelected) {
				onSelectedNodeIdsChange([...nextSelected]);
			}
		},
		[
			onSelectedNodeIdsChange,
			removeElements,
			selectedNodeIds,
			updateNodePosition,
		],
	);

	const onEdgesChange = useCallback(
		(changes: EdgeChange[]): void => {
			const removed: string[] = [];
			let nextSelected: Set<string> | null = null;
			for (const change of changes) {
				if (change.type === "remove") {
					removed.push(change.id);
				}
				if (change.type === "select") {
					nextSelected = nextSelected ?? new Set(selectedTransitionIds);
					if (change.selected) {
						nextSelected.add(change.id);
					} else {
						nextSelected.delete(change.id);
					}
				}
			}

			if (removed.length > 0) {
				removeElements({ transitionIds: removed });
				onSelectedTransitionIdsChange(
					selectedTransitionIds.filter((id) => !removed.includes(id)),
				);
			}
			if (nextSelected) {
				onSelectedTransitionIdsChange([...nextSelected]);
			}
		},
		[
			onSelectedTransitionIdsChange,
			removeElements,
			selectedTransitionIds,
		],
	);

	const onConnect = useCallback(
		(connection: Connection): void => {
			if (!connection.source || !connection.target || connection.source === connection.target) {
				return;
			}
			const id = nextTransitionId(workflow.transitions);
			addTransition({
				id,
				from: connection.source,
				to: connection.target,
				event: `to_${connection.target}`,
			});
			syncSelection([], [id]);
		},
		[addTransition, syncSelection, workflow.transitions],
	);

	const onSelectionChange = useCallback(
		(params: OnSelectionChangeParams): void => {
			syncSelection(
				params.nodes.map((node) => node.id),
				params.edges.map((edge) => edge.id),
			);
		},
		[syncSelection],
	);

	const dropPosition = useCallback(
		(event: React.DragEvent<HTMLDivElement>): CanvasPosition => {
			if (reactFlowInstance) {
				return reactFlowInstance.screenToFlowPosition({
					x: event.clientX,
					y: event.clientY,
				});
			}
			const bounds = wrapperRef.current?.getBoundingClientRect();
			return {
				x: bounds ? event.clientX - bounds.left : 80,
				y: bounds ? event.clientY - bounds.top : 80,
			};
		},
		[reactFlowInstance],
	);

	const onDrop = useCallback(
		(event: React.DragEvent<HTMLDivElement>): void => {
			event.preventDefault();
			const rawType =
				event.dataTransfer.getData(PALETTE_MIME) ||
				event.dataTransfer.getData("text/plain");
			if (!hasNodePaletteType(nodePalette, rawType)) return;
			onAddNode(rawType, dropPosition(event));
		},
		[dropPosition, nodePalette, onAddNode],
	);

	const onDragOver = useCallback((event: React.DragEvent<HTMLDivElement>): void => {
		event.preventDefault();
		event.dataTransfer.dropEffect = "copy";
	}, []);

	useEffect(() => {
		if (!focusNodeId) return;
		if (!withReactFlow) {
			onFocusHandled();
			return;
		}
		if (!reactFlowInstance || !workflow.states.some((state) => state.id === focusNodeId)) {
			return;
		}
		window.requestAnimationFrame(() => {
			reactFlowInstance.fitView({
				nodes: [{ id: focusNodeId }],
				padding: 0.35,
				duration: 250,
			});
			onFocusHandled();
		});
	}, [focusNodeId, onFocusHandled, reactFlowInstance, withReactFlow, workflow.states]);

	const loadStarterTemplate = useCallback((): void => {
		store.getState().setWorkflow({
			id: workflow.id || "new_workflow",
			name: workflow.name || "New workflow",
			version: typeof workflow.version === "number" ? workflow.version : 1,
			initial_state: "intake",
			states: [
				{ id: "intake", name: "Intake", kind: "manual_review" },
				{ id: "review", name: "Review", kind: "manual_review" },
				{ id: "approved", name: "Approved", kind: "terminal_success" },
				{ id: "rejected", name: "Rejected", kind: "terminal_fail" },
			],
			transitions: [
				{ id: "t_submit", from: "intake", to: "review", event: "submit" },
				{ id: "t_approve", from: "review", to: "approved", event: "approve" },
				{ id: "t_reject", from: "review", to: "rejected", event: "reject" },
			],
			terminal_states: ["approved", "rejected"],
		});
	}, [store, workflow.id, workflow.name, workflow.version]);

	const emptyState = (
		<EmptyCanvasState
			onAddState={() =>
				onAddNode(
					nodePalette[0]?.type ?? "state",
					reactFlowInstance?.screenToFlowPosition({ x: 180, y: 160 }),
				)
			}
			onLoadTemplate={loadStarterTemplate}
		/>
	);

	return (
		<section
			className="ff-designer__canvas-shell"
			style={{
				display: "grid",
				gridTemplateColumns: "180px minmax(0, 1fr)",
				minHeight: 480,
				minWidth: 0,
				border: "1px solid var(--ff-designer-border, #e5e7eb)",
				borderRadius: 8,
				overflow: "hidden",
				background: "var(--ff-designer-canvas-bg, #ffffff)",
			}}
		>
			<NodePalette items={nodePalette} onAddNode={onAddNode} />
			<div
				ref={wrapperRef}
				data-testid="ff-canvas"
				role="region"
				aria-label="Workflow canvas"
				onDragOver={onDragOver}
				onDrop={onDrop}
				style={{ position: "relative", width: "100%", height: "100%", minHeight: 480 }}
			>
				<div
					role="group"
					aria-label="Canvas layout"
					style={{ position: "absolute", top: 8, right: 8, zIndex: 5, display: "flex", gap: 4 }}
				>
					{(["free", "flowchart"] as CanvasLayoutMode[]).map((mode) => (
						<button
							key={mode}
							type="button"
							data-testid={`layout-${mode}`}
							aria-pressed={layoutMode === mode}
							onClick={() => setLayoutMode(mode)}
							style={{ fontSize: 12, padding: "2px 8px", fontWeight: layoutMode === mode ? 700 : 400 }}
						>
							{mode === "free" ? "Free" : "Flowchart"}
						</button>
					))}
					{layoutMode === "flowchart" ? (
						<div role="group" aria-label="Edge routing" style={{ display: "flex", gap: 4 }}>
							{(["obstacle", "layered"] as RouteStrategy[]).map((strategy) => (
								<button
									key={strategy}
									type="button"
									data-testid={`route-${strategy}`}
									aria-pressed={routeStrategy === strategy}
									onClick={() => setRouteStrategy(strategy)}
									style={{ fontSize: 12, padding: "2px 8px", fontWeight: routeStrategy === strategy ? 700 : 400 }}
								>
									{strategy === "obstacle" ? "Avoid nodes" : "Layered"}
								</button>
							))}
						</div>
					) : null}
				</div>
				{withReactFlow ? (
					<ReactFlow
						nodes={displayNodes}
						nodeTypes={flowchartNodeTypes}
						edgeTypes={labelledEdgeTypes}
						nodesDraggable={layoutMode === "free" && !readOnly}
						nodesConnectable={!readOnly}
						edges={displayEdges}
						onInit={setReactFlowInstance}
						onNodesChange={onNodesChange}
						onEdgesChange={onEdgesChange}
						onNodeClick={onNodeClick}
						onEdgeClick={onEdgeClick}
						onConnect={onConnect}
						onSelectionChange={onSelectionChange}
						connectionMode={ConnectionMode.Loose}
						deleteKeyCode={null}
						multiSelectionKeyCode={["Meta", "Control", "Shift"]}
						selectionOnDrag
						fitView
						proOptions={{ hideAttribution: true }}
					>
						<Background />
						<Controls />
					</ReactFlow>
				) : (
					<div style={{ padding: 16 }}>
						<ul>
							{workflow.states.map((state) => {
								const issues = issuesByNode.get(state.id) ?? [];
								const err = issues.filter((i) => i.severity === "error").length;
								const warn = issues.filter((i) => i.severity === "warning").length;
								return (
								<li
									key={state.id}
									data-testid={`canvas-state-${state.id}`}
									onClick={() => syncSelection([state.id], [])}
								>
									{state.name} ({state.kind})
									{err > 0 ? <span data-testid={`canvas-state-${state.id}-errors`} style={{ color: "#dc2626", marginLeft: 6 }}>⛔{err}</span> : null}
									{warn > 0 ? <span data-testid={`canvas-state-${state.id}-warnings`} style={{ color: "#d97706", marginLeft: 6 }}>⚠{warn}</span> : null}
								</li>
								);
							})}
						</ul>
						<ul>
							{workflow.transitions.map((transition) => (
								<li
									key={transition.id}
									data-testid={`canvas-transition-${transition.id}`}
									onClick={() => syncSelection([], [transition.id])}
								>
									{transition.from} -&gt; {transition.to}: {transition.event}
								</li>
							))}
						</ul>
					</div>
				)}
				{workflow.states.length === 0 ? emptyState : null}
			</div>
		</section>
	);
};

interface ClickableValidationPanelProps {
	store: DesignerStore;
	onIssueFocus: (issue: ValidationIssue) => void;
}

const ClickableValidationPanel = ({
	store,
	onIssueFocus,
}: ClickableValidationPanelProps): JSX.Element => {
	const workflow = store((s) => s.workflow);
	const issues = useMemo(() => validateWorkflow(workflow), [workflow]);
	const errors = issues.filter((issue) => issue.severity === "error");
	const warnings = issues.filter((issue) => issue.severity === "warning");

	return (
		<section data-testid="validation-panel" aria-label="Validation panel">
			<h2>
				Validation{" "}
				<span data-testid="validation-counts">
					({errors.length} errors, {warnings.length} warnings)
				</span>
			</h2>
			{issues.length === 0 ? (
				<p data-testid="validation-clean">All checks passed.</p>
			) : (
				<ul>
					{issues.map((issue, index) => (
						<li
							key={`${issue.code}-${index}`}
							data-severity={issue.severity}
						>
							<button
								type="button"
								data-testid={`validation-issue-${issue.code}-${index}`}
								data-target-node={issueTargetNodeId(issue, workflow) ?? ""}
								onClick={() => onIssueFocus(issue)}
								style={{
									width: "100%",
									border: "1px solid var(--ff-designer-border, #e5e7eb)",
									borderRadius: 8,
									background: "var(--ff-designer-button-bg, #ffffff)",
									color: "inherit",
									cursor: "pointer",
									font: "inherit",
									padding: "8px 10px",
									textAlign: "left",
								}}
							>
								<strong>[{issue.severity}]</strong> {issue.path}: {issue.message}{" "}
								<code>({issue.code})</code>
							</button>
						</li>
					))}
				</ul>
			)}
		</section>
	);
};

export const Designer = ({
	workflow,
	form,
	nodePalette,
	includeDefaultNodePalette = true,
	compareTo,
	store: externalStore,
	withReactFlow = true,
	initialTab = "canvas",
	className,
	style,
	readOnly: readOnlyProp = false,
	permissions: permissionsProp,
	role,
	roles,
	runtimeSummary,
	runtime,
	versioningApi,
}: DesignerProps): JSX.Element => {
	const permissions = roles ? permissionsForRole(roles, role) : permissionsProp;
	const readOnly = readOnlyProp || permissions?.edit === false;
	const canManageVersions = permissions?.manageVersions !== false;
	const canSimulate = permissions?.simulate !== false;
	const [fetchedSummary, setFetchedSummary] = useState<WorkflowRuntimeSummary | null>(null);
	const [fetchError, setFetchError] = useState<string | null>(null);
	const runtimeBaseUrl = runtime?.baseUrl;
	const runtimeWorkflowKey = runtime?.workflowKey;
	const runtimeFetch = runtime?.fetch;
	const overviewSummary = runtimeSummary ?? fetchedSummary;
	const overviewAvailable = runtimeSummary !== undefined || runtime !== undefined;
	const tabOrder: DesignerTab[] = [
		"canvas",
		"form",
		"validation",
		...(canSimulate ? (["simulation"] as DesignerTab[]) : []),
		"diff",
		...(overviewAvailable ? (["overview"] as DesignerTab[]) : []),
	];
	const internalStore = useMemo(
		() =>
			externalStore ??
			createDesignerStore({
				workflow,
				form: form ?? null,
				nodePalette: storeNodePalette(nodePalette),
				includeDefaultNodePalette,
			}),
		// Intentionally only build once per Designer mount.
		// eslint-disable-next-line react-hooks/exhaustive-deps
		[],
	);
	const store = externalStore ?? internalStore;
	const activeNodePalette = useMemo(
		() => normalizeDesignerNodePalette(nodePalette, includeDefaultNodePalette),
		[nodePalette, includeDefaultNodePalette],
	);
	const previousWorkflowProp = useRef(workflow);
	const previousFormProp = useRef(form);
	const [tab, setTab] = useState<DesignerTab>(initialTab);
	useEffect(() => {
		if (runtimeBaseUrl === undefined || tab !== "overview" || runtimeSummary !== undefined) return undefined;
		let cancelled = false;
		fetchOverviewSummary(runtimeBaseUrl, runtimeFetch, undefined, runtimeWorkflowKey)
			.then((summary) => {
				if (cancelled) return;
				setFetchedSummary(summary);
				setFetchError(null);
			})
			.catch((error: unknown) => {
				if (cancelled) return;
				setFetchError(error instanceof Error ? error.message : String(error));
			});
		return () => {
			cancelled = true;
		};
	}, [runtimeBaseUrl, runtimeWorkflowKey, runtimeFetch, runtimeSummary, tab]);
	// View state, not workflow state: kept out of the store so it never enters undo history.
	const [lastSimulation, setLastSimulation] = useState<SimulationSummary | null>(null);
	const [selectedNodeIds, setSelectedNodeIds] = useState<string[]>([]);
	const [selectedTransitionIds, setSelectedTransitionIds] = useState<string[]>([]);
	const [focusNodeId, setFocusNodeId] = useState<string | null>(null);
	const [commandOpen, setCommandOpen] = useState(false);
	const [commandQuery, setCommandQuery] = useState("");
	const [keyboardStatus, setKeyboardStatus] = useState("");
	const [connectingFrom, setConnectingFrom] = useState<string | null>(null);
	const connectingFromRef = useRef<string | null>(null);
	const completeConnect = useCallback((source: string, target: string) => {
		if (connectingFromRef.current !== source) return;
		connectingFromRef.current = null;
		if (!store.getState().workflow.transitions.some(
			(t) => t.from === source && t.to === target,
		)) {
			store.getState().addTransition({
				id: `${source}_${target}`, from: source, to: target,
				event: `to_${target}`,
			});
			setKeyboardStatus(`Connected ${source} to ${target}`);
		}
		setConnectingFrom(null);
	}, [store]);
	const selectedNodeIdsRef = useRef<string[]>(selectedNodeIds);
	const selectedTransitionIdsRef = useRef<string[]>(selectedTransitionIds);
	const currentWorkflowRef = useRef<WorkflowDef | null>(null);
	const tabRef = useRef<DesignerTab>(tab);
	const commandOpenRef = useRef(false);

	useEffect(() => {
		store.getState().setNodePalette(storeNodePalette(nodePalette), {
			includeDefaultNodePalette,
		});
	}, [includeDefaultNodePalette, nodePalette, store]);

	useEffect(() => {
		if (externalStore) return;
		if (workflow !== undefined && workflow !== previousWorkflowProp.current) {
			internalStore.getState().setWorkflow(workflow);
		}
		previousWorkflowProp.current = workflow;
	}, [externalStore, internalStore, workflow]);

	useEffect(() => {
		if (externalStore) return;
		if (form !== previousFormProp.current) {
			internalStore.getState().setForm(form ?? null);
		}
		previousFormProp.current = form;
	}, [externalStore, form, internalStore]);

	const undo = useCallback((): void => {
		safeUndo(store);
	}, [store]);
	const redo = useCallback((): void => {
		safeRedo(store);
	}, [store]);
	const pastSize = useStore(store.temporal, (t) => t.pastStates.length);
	const futureSize = useStore(store.temporal, (t) => t.futureStates.length);

	const currentWorkflow = store((s) => s.workflow);
	const rootClassName = ["ff-designer", className].filter(Boolean).join(" ");
	const validationIssues = useMemo(() => validateWorkflow(currentWorkflow), [currentWorkflow]);
	const errorCount = validationIssues.filter((i) => i.severity === "error").length;
	const warningCount = validationIssues.filter((i) => i.severity === "warning").length;
	// There is no save callback, so "unsaved" means the editor differs from the
	// workflow it had when it mounted, whether that came from a prop or a store.
	const [openedWith] = useState(() => JSON.stringify(currentWorkflow));
	const unsaved = JSON.stringify(currentWorkflow) !== openedWith;
	const selectionLabel = selectedNodeIds.length === 1
		? `State: ${selectedNodeIds[0]}`
		: selectedTransitionIds.length === 1
			? `Transition: ${selectedTransitionIds[0]}`
			: selectedNodeIds.length + selectedTransitionIds.length > 1
				? `${selectedNodeIds.length + selectedTransitionIds.length} selected`
				: "No selection";

	useEffect(() => {
		selectedNodeIdsRef.current = selectedNodeIds;
	}, [selectedNodeIds]);

	useEffect(() => {
		selectedTransitionIdsRef.current = selectedTransitionIds;
	}, [selectedTransitionIds]);

	useEffect(() => {
		currentWorkflowRef.current = currentWorkflow;
	}, [currentWorkflow]);

	useEffect(() => {
		tabRef.current = tab;
	}, [tab]);

	useEffect(() => {
		commandOpenRef.current = commandOpen;
	}, [commandOpen]);

	const addNode = useCallback(
		(type: NodePaletteType, position: CanvasPosition = { x: 80, y: 80 }): void => {
			store.getState().addNode({ type, position });
			setTab("canvas");
		},
		[store],
	);

	const clearSelection = useCallback((): void => {
		setSelectedNodeIds([]);
		setSelectedTransitionIds([]);
		store.getState().select({ kind: "none" });
	}, [store]);

	const removeSelected = useCallback((): void => {
		const stateIds = selectedNodeIdsRef.current;
		const transitionIds = selectedTransitionIdsRef.current;
		if (stateIds.length === 0 && transitionIds.length === 0) return;
		store.getState().removeElements({
			stateIds,
			transitionIds,
		});
		clearSelection();
	}, [clearSelection, store]);

	const focusIssue = useCallback(
		(issue: ValidationIssue): void => {
			const nodeId = issueTargetNodeId(issue, currentWorkflow);
			if (!nodeId) return;
			setSelectedNodeIds([nodeId]);
			setSelectedTransitionIds([]);
			store.getState().select({ kind: "state", id: nodeId });
			setFocusNodeId(nodeId);
			setTab("canvas");
		},
		[currentWorkflow, store],
	);

	useEffect(() => {
		const onKeyDown = (event: KeyboardEvent): void => {
			if (readOnly || isEditableKeyTarget(event.target)) return;
			const key = event.key.toLowerCase();
			const commandKey = event.ctrlKey || event.metaKey;
			const command = mapKey(event);
			if (command === "connect") {
				const source = selectedNodeIdsRef.current[0];
				if (source) {
					connectingFromRef.current = source;
					setConnectingFrom(source);
					setKeyboardStatus(`Connect from ${source}: select a target state`);
					event.preventDefault();
				}
				return;
			}
			if (command === "move" || command === "move_fast") {
				const step = command === "move" ? 20 : 100;
				const dx = event.key === "ArrowRight" ? step : -step;
				for (const id of selectedNodeIdsRef.current) {
					const position = store.getState().nodes[id]?.position;
					if (position) store.getState().updateNodePosition(id, { x: position.x + dx, y: position.y });
				}
				setKeyboardStatus(`Moved selection ${dx}px horizontally`);
				event.preventDefault();
				return;
			}
			if (command === "splice") {
				const transitionId = selectedTransitionIdsRef.current[0];
				const transition = store.getState().workflow.transitions.find(
					(t) => t.id === transitionId,
				);
				if (transition) {
					const nodeId = `splice_${transitionId}`;
					store.getState().addNode({
						type: "automatic", position: { x: 200, y: 120 },
					});
					store.getState().removeTransition(transitionId);
					store.getState().addTransition({ ...transition, to: nodeId });
					store.getState().addTransition({
						id: `${transitionId}_tail`,
						from: nodeId, to: transition.to,
						event: `to_${transition.to}`,
					});
					setKeyboardStatus(`Spliced ${transitionId} at ${nodeId}`);
					event.preventDefault();
				}
				return;
			}
			if (command === "add") {
				const target = event.target as HTMLElement | null;
				if (target && ["BUTTON", "INPUT", "TEXTAREA"].includes(target.tagName)) return;
				addNode((activeNodePalette[0]?.type ?? "state") as NodePaletteType);
				setKeyboardStatus("State added");
				event.preventDefault();
				return;
			}

			if (event.key === "Delete" || event.key === "Backspace") {
				if (
					selectedNodeIdsRef.current.length > 0 ||
					selectedTransitionIdsRef.current.length > 0
				) {
					event.preventDefault();
					removeSelected();
				}
				return;
			}

			if (commandKey && key === "z" && event.shiftKey) {
				event.preventDefault();
				redo();
				return;
			}
			if (commandKey && key === "z") {
				event.preventDefault();
				undo();
				return;
			}
			if (commandKey && key === "y") {
				event.preventDefault();
				redo();
				return;
			}
			if (commandKey && key === "k") {
				event.preventDefault();
				setCommandOpen((v) => !v);
				return;
			}
			if (commandKey && key === "a" && tabRef.current === "canvas") {
				const workflowForSelection = currentWorkflowRef.current;
				if (!workflowForSelection) return;
				event.preventDefault();
				setSelectedNodeIds(workflowForSelection.states.map((state) => state.id));
				setSelectedTransitionIds(
					workflowForSelection.transitions.map((transition) => transition.id),
				);
				store.getState().select({ kind: "none" });
				return;
			}
			if (event.key === "Escape") {
				event.preventDefault();
				if (commandOpenRef.current) { setCommandOpen(false); setCommandQuery(""); return; }
				clearSelection();
			}
		};

		window.addEventListener("keydown", onKeyDown);
		return () => window.removeEventListener("keydown", onKeyDown);
	}, [
		clearSelection,
		redo,
		removeSelected,
		store,
		undo,
	]);

	const commands = useMemo(() => {
		const q = commandQuery.trim().toLowerCase();
		const items: Array<{ id: string; label: string; run: () => void }> = [
			{ id: "tab-canvas", label: "Go to canvas", run: () => setTab("canvas") },
			{ id: "tab-form", label: "Go to form builder", run: () => setTab("form") },
			{ id: "tab-validation", label: "Go to validation", run: () => setTab("validation") },
			{ id: "tab-simulation", label: "Go to simulation", run: () => setTab("simulation") },
			{ id: "tab-diff", label: "Go to diff", run: () => setTab("diff") },
			{ id: "add-state", label: "Add state node", run: () => addNode((activeNodePalette[0]?.type ?? "state") as NodePaletteType) },
			{ id: "undo", label: "Undo (Cmd/Ctrl+Z)", run: () => undo() },
			{ id: "redo", label: "Redo (Cmd/Ctrl+Shift+Z)", run: () => redo() },
			...currentWorkflow.states.map((st) => ({ id: `state-${st.id}`, label: `Select state: ${st.name || st.id}`, run: () => { if (connectingFromRef.current && connectingFromRef.current !== st.id) { completeConnect(connectingFromRef.current, st.id); return; } setSelectedNodeIds([st.id]); setSelectedTransitionIds([]); store.getState().select({ kind: "state", id: st.id }); setTab("canvas"); setFocusNodeId(st.id); } })),
			...currentWorkflow.transitions.map((tr) => ({ id: `tr-${tr.id}`, label: `Select transition: ${tr.id} (${tr.event || "event"})`, run: () => { setSelectedTransitionIds([tr.id]); setSelectedNodeIds([]); store.getState().select({ kind: "transition", id: tr.id }); setTab("canvas"); } })),
		];
		return q ? items.filter((i) => i.label.toLowerCase().includes(q)) : items;
	}, [addNode, commandQuery, activeNodePalette, completeConnect, currentWorkflow.states, currentWorkflow.transitions, redo, store, undo]);

	return (
		<div
			data-testid="ff-designer"
			aria-label="Flowforge designer"
			className={rootClassName}
			style={style}
		>
			{versioningApi ? <VersioningPanel api={versioningApi} /> : null}
			{readOnly ? (
				<p role="status" data-testid="designer-readonly" style={{ margin: 0, padding: "6px 10px", fontSize: 12, background: "#fff7ed", color: "#92400e" }}>
					Read-only: you can view this workflow but not change it.
				</p>
			) : null}
			<header data-testid="designer-toolbar" className="ff-designer__toolbar">
				<nav aria-label="Designer views" className="ff-designer__tabs">
					<div
						role="tablist"
						aria-label="Designer views"
						style={{ display: "contents" }}
						onKeyDown={(event) => {
							if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
							const order = tabOrder;
							const index = order.indexOf(tab);
							const step = event.key === "ArrowRight" ? 1 : -1;
							const next = order[(index + step + order.length) % order.length];
							event.preventDefault();
							setTab(next);
							document.getElementById(`tab-${next}`)?.focus();
						}}
					>
					{tabOrder.map(
						(t) => (
							<button
								id={`tab-${t}`}
								key={t}
								type="button"
								className="ff-designer__tab"
								data-testid={`tab-${t}`}
								data-active={tab === t}
								role="tab"
								aria-selected={tab === t}
								aria-controls="ff-designer-main"
								tabIndex={tab === t ? 0 : -1}
								onClick={() => setTab(t)}
							>
								{t}{t === "validation" && (errorCount > 0 || warningCount > 0) ? ` (${errorCount}/${warningCount})` : ""}
							</button>
						),
					)}
					</div>
				</nav>
				<button type="button" className="ff-designer__undo" data-testid="undo" onClick={undo} disabled={pastSize === 0} title="Undo (Cmd/Ctrl+Z)">
					Undo ({pastSize})
				</button>
				<button type="button" className="ff-designer__redo" data-testid="redo" onClick={redo} disabled={futureSize === 0} title="Redo (Cmd/Ctrl+Shift+Z)">
					Redo ({futureSize})
				</button>
				<details data-testid="keyboard-help">
					<summary>Keyboard</summary>
					<table><caption>Keyboard commands</caption>
						<thead><tr><th scope="col">Action</th><th scope="col">Key</th></tr></thead>
						<tbody>
							<tr><td>Add state</td><td>Enter</td></tr>
							<tr><td>Connect</td><td>C</td></tr>
							<tr><td>Splice edge</td><td>S</td></tr>
							<tr><td>Move 20px</td><td>Left/Right arrow</td></tr>
							<tr><td>Move 100px</td><td>Shift+Left/Right</td></tr>
							<tr><td>Cancel</td><td>Escape</td></tr>
							<tr><td>Delete</td><td>Delete</td></tr>
							<tr><td>Undo / Redo</td><td>Cmd/Ctrl+Z / Shift+Z</td></tr>
							<tr><td>Command palette</td><td>Cmd/Ctrl+K</td></tr>
						</tbody>
					</table>
				</details>
				<button type="button" data-testid="command-palette-open" aria-label="Command palette ⌘K" onClick={() => setCommandOpen(true)} title="Command palette (Cmd/Ctrl+K)" style={{ marginLeft: "auto" }}>
					⌘K
				</button>
			</header>
			<div data-testid="designer-statusbar" aria-label="Designer status" style={{ display: "flex", gap: 12, flexWrap: "wrap", padding: "6px 10px", fontSize: 12, borderBottom: "1px solid var(--ff-designer-border, #e5e7eb)", background: "var(--ff-designer-status-bg, #f8fafc)" }}>
				<span data-testid="keyboard-status" role="status">{keyboardStatus}</span>
				<span data-testid="status-selection"><strong>Selection:</strong> {selectionLabel}</span>
				<button
					type="button"
					data-testid="status-validation"
					onClick={() => setTab("validation")}
					style={{ color: errorCount > 0 ? "#b91c1c" : warningCount > 0 ? "#92400e" : "#166534", background: "none", border: "none", padding: 0, fontSize: 12, cursor: "pointer" }}
				>
					<strong>Validation:</strong> {errorCount} errors, {warningCount} warnings
				</button>
				<span data-testid="status-unsaved" style={{ color: unsaved ? "#92400e" : "#166534" }}>
					<strong>Changes:</strong> {unsaved ? "unsaved" : "none"}
				</span>
				<span data-testid="status-simulation">
					<strong>Last simulation:</strong>{" "}
					{lastSimulation
						? `${lastSimulation.terminated ? "completed" : "blocked"} at ${lastSimulation.finalState ?? "(none)"}`
						: "not run"}
				</span>
				<span data-testid="status-states"><strong>States:</strong> {currentWorkflow.states.length}</span>
				<span data-testid="status-transitions"><strong>Transitions:</strong> {currentWorkflow.transitions.length}</span>
				<button type="button" data-testid="status-goto-validation" onClick={() => setTab("validation")} style={{ marginLeft: "auto", fontSize: 12 }}>Open validation</button>
			</div>

			{/* Editing controls are disabled in read-only mode. Tabs stay usable so viewers can read every view. */}
			<fieldset
				disabled={readOnly && (tab === "canvas" || tab === "form")}
				style={{ border: 0, margin: 0, padding: 0, minWidth: 0, display: "contents" }}
			>
			<section id="ff-designer-main" role="tabpanel" data-testid="designer-main" aria-label="Workflow editor" className="ff-designer__main">
				{tab === "canvas" ? (
					<>
						<EditableCanvas
							store={store}
							readOnly={readOnly}
							withReactFlow={withReactFlow}
							nodePalette={activeNodePalette}
							selectedNodeIds={selectedNodeIds}
							selectedTransitionIds={selectedTransitionIds}
							focusNodeId={focusNodeId}
							onFocusHandled={() => setFocusNodeId(null)}
							onAddNode={addNode}
							onSelectedNodeIdsChange={setSelectedNodeIds}
							onSelectedTransitionIdsChange={setSelectedTransitionIds}
							connectingFrom={connectingFrom}
							onConnectComplete={completeConnect}
							validationIssues={validationIssues}
						/>
						<PropertyPanel store={store} />
					</>
				) : null}
				{tab === "form" ? (
					<>
						<FormBuilder store={store} />
						<PropertyPanel store={store} />
					</>
				) : null}
				{tab === "validation" ? (
					<ClickableValidationPanel store={store} onIssueFocus={focusIssue} />
				) : null}
				{tab === "simulation" && canSimulate ? <SimulationPanel store={store} onResult={setLastSimulation} /> : null}
					{tab === "overview" && overviewAvailable ? (
						overviewSummary ? (
							<RuntimeOverview workflow={currentWorkflow} summary={overviewSummary} />
						) : fetchError ? (
							<p role="alert" data-testid="overview-error" style={{ padding: 12, color: "#b91c1c" }}>
								Runtime figures could not be loaded: {fetchError}
							</p>
						) : (
							<p role="status" data-testid="overview-loading" style={{ padding: 12 }}>Loading runtime figures…</p>
						)
					) : null}
				{tab === "diff" ? (
					compareTo ? (
						<DiffViewer
							before={compareTo}
							after={currentWorkflow}
							onRevert={(entry) => store.getState().setWorkflow(revertEntry(currentWorkflow, entry))}
							onBumpVersion={canManageVersions ? () =>
								store.getState().setWorkflow({ ...currentWorkflow, version: currentWorkflow.version + 1 })
							: undefined}
						/>
					) : (
						<p data-testid="diff-no-compare">
							Pass a `compareTo` workflow to see version diffs.
						</p>
					)
				) : null}
			</section>
			</fieldset>

			{commandOpen ? (
				<div data-testid="command-palette" role="dialog" aria-label="Command palette" style={{ position: "fixed", inset: 0, background: "rgba(15,23,42,0.35)", display: "grid", placeItems: "start center", paddingTop: 80, zIndex: 50 }} onClick={() => { setCommandOpen(false); setCommandQuery(""); }}>
					<div style={{ width: "min(640px, 92vw)", background: "#fff", borderRadius: 10, padding: 12, boxShadow: "0 20px 40px rgba(0,0,0,.2)" }} onClick={(e) => e.stopPropagation()}>
						<input data-testid="command-palette-input" autoFocus value={commandQuery} onChange={(e) => setCommandQuery(e.target.value)} placeholder="Type a command or state name..." style={{ width: "100%", padding: 10, marginBottom: 8 }} />
						<ul style={{ listStyle: "none", margin: 0, padding: 0, maxHeight: 320, overflow: "auto" }}>
							{commands.slice(0, 30).map((cmd) => (
								<li key={cmd.id}>
									<button type="button" data-testid={`command-${cmd.id}`} style={{ width: "100%", textAlign: "left", padding: "8px 10px", background: "transparent", border: "none", cursor: "pointer" }} onClick={() => { cmd.run(); setCommandOpen(false); setCommandQuery(""); }}>
										{cmd.label}
									</button>
								</li>
							))}
							{commands.length === 0 ? <li style={{ padding: 10, color: "#64748b" }}>No matches</li> : null}
						</ul>
					</div>
				</div>
			) : null}
		</div>
	);
};
