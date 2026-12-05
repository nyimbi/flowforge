/** Clipboard helpers (M4 U4-9). */

export interface ClipboardPayload {
  states: { id: string; name: string; kind: string }[];
  transitions: { id: string; from: string; to: string; event: string }[];
}

export function copySelection(states: any[], transitions: any[]): ClipboardPayload {
  return {
    states: states.map((s) => ({ id: s.id, name: s.name, kind: s.kind })),
    transitions: transitions.map((t) => ({ id: t.id, from: t.from, to: t.to, event: t.event })),
  };
}

export function pasteOffset(payload: ClipboardPayload, _offset: number = 40): ClipboardPayload {
  const idMap = new Map<string, string>();
  const states = payload.states.map((s, i) => {
    const newId = `${s.id}_copy${i}`;
    idMap.set(s.id, newId);
    return { ...s, id: newId, name: `${s.name} (copy)` };
  });
  const transitions = payload.transitions.map((t, i) => ({
    ...t,
    id: `${t.id}_copy${i}`,
    from: idMap.get(t.from) || t.from,
    to: idMap.get(t.to) || t.to,
  }));
  return { states, transitions };
}
