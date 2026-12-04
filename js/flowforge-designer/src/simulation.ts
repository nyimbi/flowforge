import type {
	SimulationBlocked,
	SimulationResult,
	SimulationStep,
	WorkflowDef,
} from "./types.js";

export interface SimulationInput {
	/** Ordered list of events to fire from the initial state. */
	events: string[];
	/** Cap on iterations to prevent infinite loops in cyclic workflows. */
	maxSteps?: number;
}

/**
 * Linear simulator: walks a workflow def by firing events one at a time,
 * picking the first matching transition out of the current state.
 *
 * Mirrors `flowforge.replay.simulator` semantics for the lightweight cases
 * the designer needs (smoke-testing a draft before publish). Guard
 * expressions are not evaluated here — that requires the full
 * `flowforge.expr` evaluator and a context object.
 */
export const simulate = (
	wf: WorkflowDef,
	input: SimulationInput,
): SimulationResult => {
	const trace: SimulationStep[] = [];
	const max = input.maxSteps ?? 256;
	const terminalSet = new Set(wf.terminal_states);

	let current = wf.initial_state;
	if (!current) {
		return { trace: [], terminated: false, final_state: null, blocked: { at: 0, event: input.events[0] ?? "", state: "", reason: "no_transition", availableEvents: [] } };
	}

	for (let i = 0; i < input.events.length; i++) {
		if (trace.length >= max) {
			return { trace, terminated: terminalSet.has(current), final_state: current, blocked: { at: i, event: input.events[i] ?? "", state: current, reason: "max_steps", availableEvents: wf.transitions.filter((t) => t.from === current).map((t) => t.event) } };
		}
		const event = input.events[i];
		const available = wf.transitions.filter((t) => t.from === current);
		const next = available.find((t) => t.event === event);
		if (!next) {
			const reason: SimulationBlocked["reason"] = terminalSet.has(current) ? "terminal" : available.length === 0 ? "no_transition" : "no_matching_event";
			return { trace, terminated: terminalSet.has(current), final_state: current, blocked: { at: i, event, state: current, reason, availableEvents: available.map((t) => t.event) } };
		}
		trace.push({ from: current, to: next.to, event, at: i });
		current = next.to;
		if (terminalSet.has(current)) {
			return { trace, terminated: true, final_state: current, blocked: { at: i + 1, event: input.events[i + 1] ?? "", state: current, reason: "terminal", availableEvents: [] } };
		}
	}

	const available = wf.transitions.filter((t) => t.from === current);
	return {
		trace,
		terminated: terminalSet.has(current),
		final_state: current,
		blocked: terminalSet.has(current)
			? { at: input.events.length, event: "", state: current, reason: "terminal", availableEvents: [] }
			: input.events.length === 0
				? { at: 0, event: "", state: current, reason: "no_transition", availableEvents: available.map((t) => t.event) }
				: undefined,
	};
};
