/** Edge splice (M4 U4-3). Insert a node into an existing edge. */

export interface Edge { id: string; from: string; to: string; }

export function spliceEdge(edges: Edge[], edgeId: string, newNodeId: string): Edge[] {
  const e = edges.find((x) => x.id === edgeId);
  if (!e) return edges;
  return edges
    .filter((x) => x.id !== edgeId)
    .concat([
      { id: `${edgeId}_a`, from: e.from, to: newNodeId },
      { id: `${edgeId}_b`, from: newNodeId, to: e.to },
    ]);
}
