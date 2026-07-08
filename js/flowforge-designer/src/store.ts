import { temporal } from "zundo";
import { create } from "zustand";

import type {
	FieldDef,
	FormSpec,
	WorkflowDef,
	WorkflowState,
	WorkflowStateKind,
	WorkflowTransition,
} from "./types.js";

export interface CanvasPosition {
	x: number;
	y: number;
}

export type BuiltInNodePaletteType = "state" | "transition" | "task" | "gate";
export type NodePaletteType = BuiltInNodePaletteType | (string & {});

export interface NodePaletteItem {
	/** Stable palette id used for clicks, drag/drop, and generated ids. */
	type: NodePaletteType;
	/** Accessible label for the palette button. */
	label: string;
	/** Short visual title. Defaults to `label`. */
	title?: string;
	/** Workflow state kind created by this palette item. */
	stateKind: WorkflowStateKind;
	/** Prefix for generated state ids. Defaults to `<type>_node`. */
	idPrefix?: string;
	/** Base display name for generated states. Defaults to `title ?? label`. */
	stateName?: string;
	/** Description for generated states. Defaults to a palette-origin message. */
	description?: string;
}

export interface DesignerNodeMeta {
	position: CanvasPosition;
}

export type DesignerNodeMap = Record<string, DesignerNodeMeta>;

export type SelectionKind =
	| { kind: "state"; id: string }
	| { kind: "transition"; id: string }
	| { kind: "field"; id: string }
	| { kind: "none" };

export interface DesignerCollaborationConflict {
	reason: "remote_patch_during_undo";
	message: string;
	localVersion: number;
	remoteVersion: number;
}

export interface DesignerCollaborationState {
	pendingUndoCount: number;
	conflict: DesignerCollaborationConflict | null;
}

export interface DesignerState {
	workflow: WorkflowDef;
	form: FormSpec | null;
	selection: SelectionKind;
	nodes: DesignerNodeMap;
	nodePalette: NodePaletteItem[];
	collaboration: DesignerCollaborationState;
	/**
	 * Designer-local version counter. Increments on every mutating
	 * action; participates in undo/redo snapshots so the safeRedo
	 * helper can detect a remote collaborator patch that landed
	 * between an `undo()` and a `redo()` call (audit-2026 JS-04).
	 */
	version: number;

	// workflow mutations
	setWorkflow: (wf: WorkflowDef) => void;
	addState: (state: WorkflowState) => void;
	addNode: (node: { type: NodePaletteType; position: CanvasPosition }) => void;
	setNodePalette: (
		items: readonly NodePaletteItem[],
		options?: { includeDefaultNodePalette?: boolean },
	) => void;
	clearCollaborationConflict: () => void;
	updateState: (id: string, patch: Partial<WorkflowState>) => void;
	updateNodePosition: (id: string, position: CanvasPosition) => void;
	removeState: (id: string) => void;
	removeElements: (selection: { stateIds?: string[]; transitionIds?: string[] }) => void;
	addTransition: (t: WorkflowTransition) => void;
	updateTransition: (id: string, patch: Partial<WorkflowTransition>) => void;
	removeTransition: (id: string) => void;

	// form mutations
	setForm: (spec: FormSpec | null) => void;
	addField: (field: FieldDef) => void;
	updateField: (id: string, patch: Partial<FieldDef>) => void;
	removeField: (id: string) => void;
	moveField: (id: string, toIndex: number) => void;

	// collaboration
	/**
	 * Apply a remote collaborator patch. Bumps `version` to ``base + 1``
	 * so any pending future undo entries become non-contiguous and the
	 * `safeRedo` helper rejects the next redo with the supplied conflict
	 * message instead of silently overwriting the remote change.
	 */
	applyRemotePatch: (patch: { workflow?: WorkflowDef; form?: FormSpec | null }) => void;

	// selection
	select: (sel: SelectionKind) => void;
}

export const emptyWorkflow = (): WorkflowDef => ({
	id: "wf-new",
	name: "New workflow",
	version: 1,
	states: [],
	transitions: [],
	initial_state: "",
	terminal_states: [],
});

type WorkflowWithMetadata = WorkflowDef & {
	metadata?: unknown;
};

export const DEFAULT_NODE_PALETTE: readonly NodePaletteItem[] = [
	{
		type: "state",
		label: "State node",
		title: "State",
		stateKind: "manual_review",
		idPrefix: "state_node",
		stateName: "State",
	},
	{
		type: "transition",
		label: "Transition node",
		title: "Transition",
		stateKind: "signal_wait",
		idPrefix: "transition_node",
		stateName: "Transition",
	},
	{
		type: "task",
		label: "Task node",
		title: "Task",
		stateKind: "automatic",
		idPrefix: "task_node",
		stateName: "Task",
	},
	{
		type: "gate",
		label: "Gate node",
		title: "Gate",
		stateKind: "parallel_fork",
		idPrefix: "gate_node",
		stateName: "Gate",
	},
];

export const normalizeNodePalette = (
	items: readonly NodePaletteItem[] = [],
	options: { includeDefaultNodePalette?: boolean } = {},
): NodePaletteItem[] => {
	const includeDefault = options.includeDefaultNodePalette ?? true;
	const palette = includeDefault ? [...DEFAULT_NODE_PALETTE, ...items] : [...items];
	const byType = new Map<string, NodePaletteItem>();
	for (const item of palette) {
		const type = item.type.trim();
		if (!type) continue;
		byType.set(type, {
			...item,
			type,
			title: item.title ?? item.label,
			idPrefix: item.idPrefix ?? `${type}_node`,
			stateName: item.stateName ?? item.title ?? item.label,
		});
	}
	return [...byType.values()];
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
	typeof value === "object" && value !== null && !Array.isArray(value);

const isCanvasPosition = (value: unknown): value is CanvasPosition => {
	if (!isRecord(value)) return false;
	return (
		typeof value.x === "number" &&
		Number.isFinite(value.x) &&
		typeof value.y === "number" &&
		Number.isFinite(value.y)
	);
};

const workflowMetadata = (workflow: WorkflowDef): Record<string, unknown> => {
	const metadata = (workflow as WorkflowWithMetadata).metadata;
	return isRecord(metadata) ? metadata : {};
};

const workflowNodes = (workflow: WorkflowDef): DesignerNodeMap => {
	const metadata = workflowMetadata(workflow);
	const rawNodes = metadata.nodes;
	if (!isRecord(rawNodes)) return {};

	const nodes: DesignerNodeMap = {};
	for (const [id, rawMeta] of Object.entries(rawNodes)) {
		if (!isRecord(rawMeta) || !isCanvasPosition(rawMeta.position)) continue;
		nodes[id] = { position: rawMeta.position };
	}
	return nodes;
};

const compactNodes = (
	workflow: WorkflowDef,
	nodes: DesignerNodeMap,
): DesignerNodeMap => {
	const stateIds = new Set(workflow.states.map((state) => state.id));
	const compacted: DesignerNodeMap = {};
	for (const [id, meta] of Object.entries(nodes)) {
		if (stateIds.has(id)) {
			compacted[id] = meta;
		}
	}
	return compacted;
};

const withSerializedNodes = (
	workflow: WorkflowDef,
	nodes: DesignerNodeMap,
): WorkflowDef => {
	const compacted = compactNodes(workflow, nodes);
	const entries = Object.entries(compacted);
	const metadataWithoutNodes = Object.fromEntries(
		Object.entries(workflowMetadata(workflow)).filter(([key]) => key !== "nodes"),
	);

	if (entries.length === 0 && Object.keys(metadataWithoutNodes).length === 0) {
		return { ...workflow };
	}

	const metadata =
		entries.length === 0
			? metadataWithoutNodes
			: { ...metadataWithoutNodes, nodes: compacted };
	const withMetadata: WorkflowWithMetadata = { ...workflow, metadata };
	return withMetadata;
};

const paletteStateId = (
	item: NodePaletteItem,
	states: WorkflowState[],
): string => {
	const base = item.idPrefix ?? `${item.type}_node`;
	const used = new Set(states.map((state) => state.id));
	let index = states.length + 1;
	let id = `${base}_${index}`;
	while (used.has(id)) {
		index += 1;
		id = `${base}_${index}`;
	}
	return id;
};

const paletteState = (
	item: NodePaletteItem,
	states: WorkflowState[],
): WorkflowState => {
	const id = paletteStateId(item, states);
	const stateName = item.stateName ?? item.title ?? item.label;
	return {
		id,
		name: `${stateName} ${states.length + 1}`,
		kind: item.stateKind,
		description:
			item.description ?? `Created from the ${stateName} palette item.`,
	};
};

const paletteItemByType = (
	items: readonly NodePaletteItem[],
	type: NodePaletteType,
): NodePaletteItem | undefined => items.find((item) => item.type === type);

const COLLABORATION_CONFLICT_MESSAGE =
	"A collaborator updated this workflow while undo was in progress. " +
	"Redo refused to overwrite their change — please refresh and " +
	"re-apply your edit if it still applies.";

const emptyCollaborationState = (): DesignerCollaborationState => ({
	pendingUndoCount: 0,
	conflict: null,
});

const localMutationCollaborationState = (): DesignerCollaborationState =>
	emptyCollaborationState();

const remotePatchCollaborationState = (
	version: number,
	collaboration: DesignerCollaborationState,
): DesignerCollaborationState => ({
	pendingUndoCount: 0,
	conflict:
		collaboration.pendingUndoCount > 0
			? {
					reason: "remote_patch_during_undo",
					message: COLLABORATION_CONFLICT_MESSAGE,
					localVersion: version,
					remoteVersion: version + 1,
				}
			: collaboration.conflict,
});

const updateCollaboration = (
	store: DesignerStore,
	updater: (current: DesignerCollaborationState) => DesignerCollaborationState,
): void => {
	store.setState((state) => ({
		collaboration: updater(state.collaboration),
	}));
};

const removeWorkflowElements = (
	workflow: WorkflowDef,
	stateIds: Set<string>,
	transitionIds: Set<string>,
): WorkflowDef => {
	const states = workflow.states.filter((state) => !stateIds.has(state.id));
	const transitions = workflow.transitions.filter(
		(transition) =>
			!transitionIds.has(transition.id) &&
			!stateIds.has(transition.from) &&
			!stateIds.has(transition.to),
	);
	const initial_state = stateIds.has(workflow.initial_state)
		? states[0]?.id ?? ""
		: workflow.initial_state;
	const terminal_states = workflow.terminal_states.filter((id) => !stateIds.has(id));
	return {
		...workflow,
		states,
		transitions,
		initial_state,
		terminal_states,
	};
};

const replaceById = <T extends { id: string }>(
	list: T[],
	id: string,
	patch: Partial<T>,
): T[] => list.map((item) => (item.id === id ? { ...item, ...patch } : item));

export interface CreateStoreOptions {
	workflow?: WorkflowDef;
	form?: FormSpec | null;
	nodePalette?: readonly NodePaletteItem[];
	includeDefaultNodePalette?: boolean;
}

/**
 * Build a fresh designer store. Each Designer mount gets its own store so
 * tests and embedded usages do not share global state.
 */
export const createDesignerStore = (opts: CreateStoreOptions = {}) =>
	create<DesignerState>()(
		temporal(
			(set) => {
				const initialWorkflow = opts.workflow ?? emptyWorkflow();
				const initialNodes = workflowNodes(initialWorkflow);
				const initialNodePalette = normalizeNodePalette(opts.nodePalette, {
					includeDefaultNodePalette: opts.includeDefaultNodePalette,
				});

				/**
				 * Wrap a state-update producer so the resulting set call also
				 * bumps the version counter. Every undoable mutation should
				 * route through this helper — `selection` changes do not.
				 */
				const bump = <T extends Partial<DesignerState>>(
					producer: (s: DesignerState) => T,
				): ((s: DesignerState) => T & {
					collaboration: DesignerCollaborationState;
					version: number;
				}) => {
					return (s) => {
						const partial = producer(s);
						return {
							...partial,
							collaboration:
								partial.collaboration ?? localMutationCollaborationState(),
							version: s.version + 1,
						} as T & {
							collaboration: DesignerCollaborationState;
							version: number;
						};
					};
				};

				return {
					workflow: withSerializedNodes(initialWorkflow, initialNodes),
					form: opts.form ?? null,
					selection: { kind: "none" },
					nodes: initialNodes,
					nodePalette: initialNodePalette,
					collaboration: emptyCollaborationState(),
					version: 0,

					setWorkflow: (wf) =>
						set(
							bump(() => {
								const nodes = workflowNodes(wf);
								return {
									workflow: withSerializedNodes(wf, nodes),
									nodes,
								};
							}),
						),

					addState: (state) =>
						set(
							bump((s) => {
								const workflow = {
									...s.workflow,
									states: [...s.workflow.states, state],
									// audit-2026 JS-05: the dead
									// `state.kind === "start"` branch has been
									// removed (the canonical DSL kinds — see
									// WorkflowStateKind — don't include "start").
									// We instead seed `initial_state` with the
									// first state added when none has been
									// chosen yet, regardless of kind.
									initial_state: s.workflow.initial_state || state.id,
								};
								return { workflow: withSerializedNodes(workflow, s.nodes) };
							}),
						),

					addNode: ({ type, position }) =>
						set(
							bump((s) => {
								const item = paletteItemByType(s.nodePalette, type);
								if (!item) return {};
								const state = paletteState(item, s.workflow.states);
								const workflow = {
									...s.workflow,
									states: [...s.workflow.states, state],
									initial_state: s.workflow.initial_state || state.id,
								};
								const nodes = {
									...s.nodes,
									[state.id]: { position },
								};
								return {
									workflow: withSerializedNodes(workflow, nodes),
									nodes: compactNodes(workflow, nodes),
									selection: { kind: "state", id: state.id },
								};
							}),
						),

					setNodePalette: (items, options) =>
						set({
							nodePalette: normalizeNodePalette(items, options),
						}),

					clearCollaborationConflict: () =>
						set((s) => ({
							collaboration: {
								...s.collaboration,
								conflict: null,
							},
						})),

					updateState: (id, patch) =>
						set(
							bump((s) => {
								const workflow = {
									...s.workflow,
									states: replaceById(s.workflow.states, id, patch),
								};
								return { workflow: withSerializedNodes(workflow, s.nodes) };
							}),
						),

					updateNodePosition: (id, position) =>
						set(
							bump((s) => {
								if (!s.workflow.states.some((state) => state.id === id)) {
									return {};
								}
								const nodes = { ...s.nodes, [id]: { position } };
								return {
									workflow: withSerializedNodes(s.workflow, nodes),
									nodes: compactNodes(s.workflow, nodes),
								};
							}),
						),

					removeState: (id) =>
						set(
							bump((s) => {
								const workflow = removeWorkflowElements(
									s.workflow,
									new Set([id]),
									new Set(),
								);
								const nodes = compactNodes(workflow, s.nodes);
								return {
									workflow: withSerializedNodes(workflow, nodes),
									nodes,
									selection:
										s.selection.kind === "state" && s.selection.id === id
											? { kind: "none" }
											: s.selection,
								};
							}),
						),

					removeElements: ({ stateIds = [], transitionIds = [] }) =>
						set(
							bump((s) => {
								const statesToRemove = new Set(stateIds);
								const transitionsToRemove = new Set(transitionIds);
								if (statesToRemove.size === 0 && transitionsToRemove.size === 0) {
									return {};
								}
								const workflow = removeWorkflowElements(
									s.workflow,
									statesToRemove,
									transitionsToRemove,
								);
								const nodes = compactNodes(workflow, s.nodes);
								const selectionRemoved =
									(s.selection.kind === "state" &&
										statesToRemove.has(s.selection.id)) ||
									(s.selection.kind === "transition" &&
										transitionsToRemove.has(s.selection.id));
								return {
									workflow: withSerializedNodes(workflow, nodes),
									nodes,
									selection: selectionRemoved ? { kind: "none" } : s.selection,
								};
							}),
						),

					addTransition: (t) =>
						set(
							bump((s) => ({
								workflow: {
									...s.workflow,
									transitions: [...s.workflow.transitions, t],
								},
							})),
						),

					updateTransition: (id, patch) =>
						set(
							bump((s) => ({
								workflow: {
									...s.workflow,
									transitions: replaceById(s.workflow.transitions, id, patch),
								},
							})),
						),

					removeTransition: (id) =>
						set(
							bump((s) => ({
								workflow: {
									...s.workflow,
									transitions: s.workflow.transitions.filter(
										(t) => t.id !== id,
									),
								},
								selection:
									s.selection.kind === "transition" && s.selection.id === id
										? { kind: "none" }
										: s.selection,
							})),
						),

					setForm: (spec) => set(bump(() => ({ form: spec }))),

					addField: (field) =>
						set(
							bump((s) =>
								s.form
									? { form: { ...s.form, fields: [...s.form.fields, field] } }
									: {
											form: {
												id: "form-new",
												name: "New form",
												version: 1,
												fields: [field],
											},
										},
							),
						),

					updateField: (id, patch) =>
						set(
							bump((s) =>
								s.form
									? {
											form: {
												...s.form,
												fields: replaceById(s.form.fields, id, patch),
											},
										}
									: {},
							),
						),

					removeField: (id) =>
						set(
							bump((s) =>
								s.form
									? {
											form: {
												...s.form,
												fields: s.form.fields.filter((f) => f.id !== id),
											},
											selection:
												s.selection.kind === "field" && s.selection.id === id
													? { kind: "none" }
													: s.selection,
										}
									: {},
							),
						),

					moveField: (id, toIndex) =>
						set(
							bump((s) => {
								if (!s.form) return {};
								const fields = [...s.form.fields];
								const fromIndex = fields.findIndex((f) => f.id === id);
								if (fromIndex === -1) return {};
								const clamped = Math.max(0, Math.min(toIndex, fields.length - 1));
								const [item] = fields.splice(fromIndex, 1);
								fields.splice(clamped, 0, item);
								return { form: { ...s.form, fields } };
							}),
						),

					applyRemotePatch: (patch) =>
						set(
							bump((s) => {
								const workflow = patch.workflow ?? s.workflow;
								const nodes =
									patch.workflow === undefined ? s.nodes : workflowNodes(workflow);
								return {
									workflow: withSerializedNodes(workflow, nodes),
									nodes,
									form: patch.form !== undefined ? patch.form : s.form,
									collaboration: remotePatchCollaborationState(
										s.version,
										s.collaboration,
									),
								};
							}),
						),

					select: (selection) => set({ selection }),
				};
			},
			{
				// Track only the working DSL + version, not selection cursor —
				// selection moves should not consume undo slots.
				partialize: (state) => ({
					workflow: state.workflow,
					form: state.form,
					nodes: state.nodes,
					version: state.version,
				}),
				equality: (past, current) =>
					past.workflow === current.workflow &&
					past.form === current.form &&
					past.nodes === current.nodes &&
					past.version === current.version,
				limit: 100,
			},
		),
	);

export type DesignerStore = ReturnType<typeof createDesignerStore>;


// ---------------------------------------------------------------------------
// audit-2026 JS-04 — collaboration-aware redo
// ---------------------------------------------------------------------------

export interface SafeRedoResult {
	ok: boolean;
	/**
	 * Populated when ``ok`` is false. The store left untouched; the caller
	 * is expected to surface this message (e.g., as a toast) and refresh
	 * before attempting any further undo/redo navigation.
	 */
	message?: string;
}

/**
 * Mark the store as "non-collab mutation just happened". Public for older
 * test harnesses; normal store mutations now reset the same persisted
 * collaboration state through the `bump` helper.
 */
export function _resetUndoCount(store: DesignerStore): void {
	updateCollaboration(store, () => emptyCollaborationState());
}

/**
 * Mark the store as "remote collaborator patch landed". If a redo was
 * pending, raises the ``conflict`` flag so ``safeRedo`` refuses with a
 * clear user message rather than dropping the redo silently.
 */
export function _markRemotePatch(store: DesignerStore): void {
	const version = store.getState().version;
	updateCollaboration(store, (collaboration) =>
		remotePatchCollaborationState(version, collaboration),
	);
}

/**
 * Attempt a redo. Refuses with a collaboration-conflict message if a
 * remote patch landed while a redo was pending.
 *
 * Use:
 *
 * ```ts
 * const res = safeRedo(store);
 * if (!res.ok) toast.error(res.message);
 * ```
 */
export function safeRedo(store: DesignerStore): SafeRedoResult {
	const conflict = store.getState().collaboration.conflict;
	if (conflict) {
		updateCollaboration(store, (collaboration) => ({
			...collaboration,
			conflict: null,
			pendingUndoCount: 0,
		}));
		return {
			ok: false,
			message: conflict.message,
		};
	}
	const temporalApi = (store as unknown as {
		temporal: {
			getState: () => {
				futureStates: Array<{ version?: number }>;
				redo: () => void;
			};
		};
	}).temporal;
	const { futureStates, redo } = temporalApi.getState();
	if (futureStates.length === 0) {
		return { ok: false, message: "Nothing to redo." };
	}
	redo();
	updateCollaboration(store, (collaboration) => ({
		...collaboration,
		conflict: null,
		pendingUndoCount: Math.max(0, collaboration.pendingUndoCount - 1),
	}));
	return { ok: true };
}

/**
 * Apply a remote collaborator patch and update the persisted conflict state
 * atomically. The raw store action also records the conflict; this helper is
 * kept as the recommended public API.
 */
export function applyRemotePatch(
	store: DesignerStore,
	patch: { workflow?: WorkflowDef; form?: FormSpec | null },
): void {
	store.getState().applyRemotePatch(patch);
}

/**
 * Undo helper that mirrors ``safeRedo`` semantically — exposed for symmetry.
 */
export function safeUndo(store: DesignerStore): SafeRedoResult {
	const temporalApi = (store as unknown as {
		temporal: {
			getState: () => {
				pastStates: Array<{ version?: number }>;
				undo: () => void;
			};
		};
	}).temporal;
	const { pastStates, undo } = temporalApi.getState();
	if (pastStates.length === 0) {
		return { ok: false, message: "Nothing to undo." };
	}
	undo();
	updateCollaboration(store, (collaboration) => ({
		...collaboration,
		pendingUndoCount: collaboration.pendingUndoCount + 1,
	}));
	return { ok: true };
}
