export class DurationError extends Error {}

export function parseIsoDuration(text: string): number {
	if (typeof text !== "string" || text === "") throw new DurationError();
	const m = text.match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
	if (!m) throw new DurationError();
	// ensure at least one component and proper T placement
	if (!/^P(\d+D)?(T(\d+H)?(\d+M)?(\d+S)?)?$/.test(text)) throw new DurationError();
	// reject bare P or PT
	if (text === "P" || text === "PT") throw new DurationError();
	const days = m[1] ? parseInt(m[1], 10) : 0;
	const hours = m[2] ? parseInt(m[2], 10) : 0;
	const mins = m[3] ? parseInt(m[3], 10) : 0;
	const secs = m[4] ? parseInt(m[4], 10) : 0;
	// fractional not allowed
	if (/\./.test(text)) throw new DurationError();
	return days * 86400 + hours * 3600 + mins * 60 + secs;
}

export function formatSeconds(seconds: number): string {
	return `PT${seconds}S`;
}

// Designer shapes (minimal)
export interface DesignerState {
	id: string;
	name: string;
	kind: string;
	sla?: { due_in: string };
	escalation?: { after: string; to: string; notify?: string[] };
	extensions?: Record<string, unknown>;
	[key: string]: unknown;
}

export interface DesignerWorkflow {
	id: string;
	name: string;
	version: number;
	initial_state: string;
	terminal_states: string[];
	states: DesignerState[];
	transitions: { id: string; from: string; to: string; event: string; [k: string]: unknown }[];
	execution?: unknown;
	description?: string;
	[key: string]: unknown;
}

export interface EngineState {
	name: string;
	kind: string;
	sla?: { breach_seconds?: number; warn_pct?: number; pause_aware?: boolean; clock?: string; calendar_key?: string | null };
	signal_name?: string | null;
	extensions?: Record<string, unknown>;
	[key: string]: unknown;
}

export interface EngineWorkflow {
	key: string;
	version: string;
	subject_kind: string;
	initial_state: string;
	states: EngineState[];
	transitions?: { id: string; event: string; from_state: string; to_state: string; [k: string]: unknown }[];
	escalations?: { trigger: { kind: string; state?: string | null }; actions: { kind: string; role?: string | null; template?: string | null }[]; cooldown_seconds?: number; level?: number; after_seconds?: number; repeat?: boolean }[];
	execution?: unknown;
	metadata?: Record<string, unknown>;
	[key: string]: unknown;
}

const KNOWN_STATE_FIELDS = new Set(["id","name","kind","sla","escalation","extensions","description","assignee_role","form_id","checklist","required_documents","delegation"]);
const KNOWN_WF_FIELDS = new Set(["id","name","version","initial_state","terminal_states","states","transitions","execution","description"]);

export function toEngine(designer: DesignerWorkflow): EngineWorkflow {
	const escalations: EngineWorkflow["escalations"] = [];
	const states: EngineState[] = designer.states.map((s) => {
		const st: EngineState = { name: s.name, kind: s.kind };
		if (s.sla?.due_in) {
			st.sla = { breach_seconds: parseIsoDuration(s.sla.due_in) };
		}
		if (s.escalation) {
			escalations.push({
				trigger: { kind: "sla_breach", state: s.name },
				actions: [{ kind: "notify", role: s.escalation.to, template: (s.escalation.notify || []).join(",") }],
				after_seconds: parseIsoDuration(s.escalation.after),
			});
		}
		// extensions + unknown fields
		const ext: Record<string, unknown> = { ...(s.extensions || {}) };
		for (const k of Object.keys(s)) {
			if (!KNOWN_STATE_FIELDS.has(k) && k !== "extensions") ext[k] = s[k];
		}
		if (Object.keys(ext).length) st.extensions = ext;
		return st;
	});
	const transitions = designer.transitions.map((t) => {
		const tr: any = { id: t.id, event: t.event, from_state: t.from, to_state: t.to };
		for (const k of Object.keys(t)) {
			if (k !== "id" && k !== "from" && k !== "to" && k !== "event") tr[k] = t[k];
		}
		// rename guard? keep
		return tr;
	});
	const eng: EngineWorkflow = {
		key: designer.id,
		version: String(designer.version),
		subject_kind: designer.name || "subject",
		initial_state: designer.initial_state,
		states,
		transitions,
	};
	if (escalations.length) eng.escalations = escalations;
	if (designer.execution) eng.execution = designer.execution;
	// unknown top-level fields -> metadata? put in metadata
	const meta: Record<string, unknown> = { ...(designer.metadata as any) };
	for (const k of Object.keys(designer)) {
		if (!KNOWN_WF_FIELDS.has(k)) meta[k] = designer[k];
	}
	if (Object.keys(meta).length) eng.metadata = meta;
	return eng;
}

export function fromEngine(engine: EngineWorkflow): DesignerWorkflow {
	const states: DesignerState[] = engine.states.map((s) => {
		const st: DesignerState = { id: s.name, name: s.name, kind: s.kind };
		if (s.sla?.breach_seconds != null) {
			st.sla = { due_in: formatSeconds(s.sla.breach_seconds) };
		}
		// extensions back
		if (s.extensions) {
			st.extensions = { ...s.extensions };
			for (const k of Object.keys(s.extensions)) {
				if (!(k in st)) (st as any)[k] = s.extensions[k];
			}
		}
		// copy unknown engine fields not in known set into extensions
		const known = new Set(["name","kind","sla","signal_name","subworkflow_key","fork_items_expr","hibernate_seconds","timer_seconds","extensions"]);
		const ext = { ...(st.extensions || {}) };
		for (const k of Object.keys(s)) {
			if (!known.has(k) && k !== "extensions") ext[k] = (s as any)[k];
		}
		if (Object.keys(ext).length) st.extensions = ext;
		return st;
	});
	const transitions = (engine.transitions || []).map((t: any) => ({
		id: t.id,
		from: t.from_state,
		to: t.to_state,
		event: t.event,
		...Object.fromEntries(Object.entries(t).filter(([k]) => !["id","from_state","to_state","event"].includes(k)).map(([k,v]) => [k === "from_state" ? "from" : k === "to_state" ? "to" : k, v])),
	}));
	// escalation mapping back: find per-state escalation
	const escByState: Record<string, any> = {};
	for (const e of engine.escalations || []) {
		const st = e.trigger?.state;
		if (st) {
			const act = e.actions?.[0];
			escByState[st] = { after: formatSeconds(e.after_seconds || 0), to: act?.role || "", notify: act?.template ? [act.template] : [] };
		}
	}
	for (const st of states) {
		if (escByState[st.name]) st.escalation = escByState[st.name];
	}
	const wf: DesignerWorkflow = {
		id: engine.key,
		name: engine.subject_kind,
		version: parseInt(engine.version, 10) || 1,
		initial_state: engine.initial_state,
		terminal_states: [],
		states,
		transitions: transitions as any,
	};
	if (engine.execution) wf.execution = engine.execution as any;
	// unknown top-level -> top-level + extensions? put in wf
	return wf;
}
