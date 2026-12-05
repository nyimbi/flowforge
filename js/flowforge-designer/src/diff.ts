import type { DiffEntry, WorkflowDef } from "./types.js";

const indexById = <T extends { id: string }>(items: T[]): Map<string, T> => {
	const out = new Map<string, T>();
	for (const item of items) out.set(item.id, item);
	return out;
};

const shallowEqual = (a: unknown, b: unknown): boolean => {
	if (a === b) return true;
	if (a === null || b === null) return false;
	if (typeof a !== "object" || typeof b !== "object") return false;
	const ao = a as Record<string, unknown>;
	const bo = b as Record<string, unknown>;
	const ak = Object.keys(ao);
	const bk = Object.keys(bo);
	if (ak.length !== bk.length) return false;
	for (const k of ak) {
		const av = ao[k];
		const bv = bo[k];
		if (typeof av === "object" && av !== null && typeof bv === "object" && bv !== null) {
			if (JSON.stringify(av) !== JSON.stringify(bv)) return false;
		} else if (av !== bv) {
			return false;
		}
	}
	return true;
};

/**
 * Compute a structural diff between two workflow versions.
 *
 * Output is a flat list of `added | removed | modified` entries, each
 * pointing to a JSON-pointer-ish path. The DiffViewer turns these into a
 * grouped UI; downstream tools (release notes, audit) can consume the same
 * shape directly.
 */
export const diffWorkflows = (
	before: WorkflowDef,
	after: WorkflowDef,
): DiffEntry[] => {
	const entries: DiffEntry[] = [];

	if (before.name !== after.name) {
		entries.push({ kind: "modified", path: "name", before: before.name, after: after.name });
	}
	if (before.version !== after.version) {
		entries.push({
			kind: "modified",
			path: "version",
			before: before.version,
			after: after.version,
		});
	}
	if (before.initial_state !== after.initial_state) {
		entries.push({
			kind: "modified",
			path: "initial_state",
			before: before.initial_state,
			after: after.initial_state,
		});
	}

	const beforeStates = indexById(before.states);
	const afterStates = indexById(after.states);
	for (const [id, s] of afterStates) {
		const prev = beforeStates.get(id);
		if (!prev) {
			entries.push({ kind: "added", path: `states/${id}`, after: s });
		} else if (!shallowEqual(prev, s)) {
			entries.push({ kind: "modified", path: `states/${id}`, before: prev, after: s });
		}
	}
	for (const [id, s] of beforeStates) {
		if (!afterStates.has(id)) {
			entries.push({ kind: "removed", path: `states/${id}`, before: s });
		}
	}

	const beforeTrans = indexById(before.transitions);
	const afterTrans = indexById(after.transitions);
	for (const [id, t] of afterTrans) {
		const prev = beforeTrans.get(id);
		if (!prev) {
			entries.push({ kind: "added", path: `transitions/${id}`, after: t });
		} else if (!shallowEqual(prev, t)) {
			entries.push({ kind: "modified", path: `transitions/${id}`, before: prev, after: t });
		}
	}
	for (const [id, t] of beforeTrans) {
		if (!afterTrans.has(id)) {
			entries.push({ kind: "removed", path: `transitions/${id}`, before: t });
		}
	}

	return entries;
};

export type ChangeImpact = "breaking" | "additive" | "cosmetic";

const TRANSITION_ROUTING_FIELDS = ["from", "to", "event"] as const;

/**
 * Says what a change does to running instances and to clients that fire
 * events. Removing a state or transition, changing where a transition goes,
 * or changing the initial state can strand instances or reject events that
 * used to work, so those are breaking. Additions only widen what the workflow
 * accepts. Names, versions, and other fields are cosmetic.
 */
export const classifyChange = (entry: DiffEntry): ChangeImpact => {
	if (entry.kind === "added") return "additive";
	if (entry.kind === "removed") return "breaking";
	if (entry.path === "initial_state") return "breaking";
	if (entry.path.startsWith("states/")) {
		const before = entry.before as { kind?: unknown } | undefined;
		const after = entry.after as { kind?: unknown } | undefined;
		return before?.kind !== after?.kind ? "breaking" : "cosmetic";
	}
	if (entry.path.startsWith("transitions/")) {
		const before = (entry.before ?? {}) as Record<string, unknown>;
		const after = (entry.after ?? {}) as Record<string, unknown>;
		const routingChanged = TRANSITION_ROUTING_FIELDS.some((f) => before[f] !== after[f]);
		return routingChanged ? "breaking" : "cosmetic";
	}
	return "cosmetic";
};

const replaceOrInsert = <T extends { id: string }>(
	items: T[],
	id: string,
	value: T | undefined,
): T[] => {
	const without = items.filter((item) => item.id !== id);
	if (value === undefined) return without;
	const index = items.findIndex((item) => item.id === id);
	if (index === -1) return [...without, value];
	return [...items.slice(0, index), value, ...items.slice(index + 1)];
};

/**
 * Returns the workflow with one diff entry undone: the entry's baseline value is
 * restored, and an added item is removed. Other entries are left as they are.
 */
export const revertEntry = (wf: WorkflowDef, entry: DiffEntry): WorkflowDef => {
	const [collection, id] = entry.path.split("/", 2);
	if (collection === "states") {
		return {
			...wf,
			states: replaceOrInsert(wf.states, id, entry.kind === "added" ? undefined : (entry.before as WorkflowDef["states"][number])),
		};
	}
	if (collection === "transitions") {
		return {
			...wf,
			transitions: replaceOrInsert(
				wf.transitions,
				id,
				entry.kind === "added" ? undefined : (entry.before as WorkflowDef["transitions"][number]),
			),
		};
	}
	if (entry.path === "name" || entry.path === "version" || entry.path === "initial_state") {
		return { ...wf, [entry.path]: entry.before };
	}
	return wf;
};

export interface VersionAdvice {
	changes: number;
	breaking: number;
	/** True when the working copy has a higher version than the baseline. */
	bumped: boolean;
	/** Null when no action is needed. */
	message: string | null;
}

/**
 * Checks whether the version moved to match the changes. Breaking changes
 * with an unchanged version are the case that strands clients, so they get the
 * strongest message. Any change without a bump gets a plain reminder.
 */
export const versionAdvice = (before: WorkflowDef, after: WorkflowDef): VersionAdvice => {
	const entries = diffWorkflows(before, after);
	const breaking = entries.filter((e) => classifyChange(e) === "breaking").length;
	const bumped = after.version > before.version;
	let message: string | null = null;
	if (entries.length > 0 && !bumped) {
		message =
			breaking > 0
				? `${breaking} breaking change${breaking === 1 ? "" : "s"} with version ${after.version} unchanged. Clients pinned to this version will break. Bump the version before publishing.`
				: `Changes since version ${before.version} with the version unchanged. Bump the version before publishing.`;
	}
	return { changes: entries.length, breaking, bumped, message };
};
