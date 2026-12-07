/** Workflow document as Yjs shared types (U25). */

import * as Y from "yjs";

export interface CollabState {
  id: string;
  name: string;
  kind: string;
}

export interface CollabTransition {
  id: string;
  event: string;
  from_state: string;
  to_state: string;
}

const STATES = "states";
const TRANSITIONS = "transitions";

export function applyWorkflowToDoc(
  doc: Y.Doc,
  states: CollabState[],
  transitions: CollabTransition[],
): void {
  doc.transact(() => {
    const stateMap = doc.getMap<CollabState>(STATES);
    for (const state of states) {
      stateMap.set(state.id, { ...state });
    }
    const transitionMap = doc.getMap<CollabTransition>(TRANSITIONS);
    for (const transition of transitions) {
      transitionMap.set(transition.id, { ...transition });
    }
  });
}

export function fromYDoc(doc: Y.Doc): {
  states: CollabState[];
  transitions: CollabTransition[];
} {
  const states = Array.from(doc.getMap<CollabState>(STATES).values()).map((value) => ({ ...value }));
  const transitions = Array.from(doc.getMap<CollabTransition>(TRANSITIONS).values()).map(
    (value) => ({ ...value }),
  );
  states.sort((a, b) => a.id.localeCompare(b.id));
  transitions.sort((a, b) => a.id.localeCompare(b.id));
  return { states, transitions };
}

/** Exchange updates between peers without a server (also used by tests). */
export function exchangeUpdates(left: Y.Doc, right: Y.Doc): void {
  Y.applyUpdate(right, Y.encodeStateAsUpdate(left));
  Y.applyUpdate(left, Y.encodeStateAsUpdate(right));
}
