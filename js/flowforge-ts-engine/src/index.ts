/** TypeScript workflow engine with Python-compatible transition selection (U24). */

export interface StateDef {
  name: string;
  kind: string;
}

export interface Transition {
  id: string;
  event: string;
  from_state: string;
  to_state: string;
  priority?: number;
}

export interface WorkflowDefLike {
  key: string;
  initial_state: string;
  states: StateDef[];
  transitions: Transition[];
}

export interface FireResult {
  state: string;
  transitionId: string | null;
  blocked: boolean;
}

/** Select one transition: highest priority, then lexicographic id tie-break. */
export function selectTransition(
  definition: WorkflowDefLike,
  state: string,
  event: string,
): Transition | null {
  const candidates = definition.transitions
    .filter((transition) => transition.from_state === state && transition.event === event)
    .sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0) || a.id.localeCompare(b.id));
  return candidates[0] ?? null;
}

/** Two-phase fire: choose a transition, then commit the state change. */
export function fire(
  definition: WorkflowDefLike,
  state: string,
  event: string,
): FireResult {
  const chosen = selectTransition(definition, state, event);
  if (!chosen) {
    return { state, transitionId: null, blocked: true };
  }
  return { state: chosen.to_state, transitionId: chosen.id, blocked: false };
}

/** Replay a canonical event log fixture and return the final state. */
export function replay(definition: WorkflowDefLike, events: string[]): FireResult {
  let state = definition.initial_state;
  let last: FireResult = { state, transitionId: null, blocked: false };
  for (const event of events) {
    last = fire(definition, state, event);
    state = last.state;
  }
  return last;
}

/** Stable canonical hash used by cross-runtime parity checks. */
export function stateHash(state: string, transitionId: string | null): string {
  const input = `${state}|${transitionId ?? ""}`;
  let hash = 2166136261;
  for (let index = 0; index < input.length; index += 1) {
    hash ^= input.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}
