/** Swimlane grouping (M4 U4-11). */

export interface LaneNode { id: string; swimlane: string; y: number; }

export function groupByLane(nodes: LaneNode[]): Record<string, LaneNode[]> {
  const out: Record<string, LaneNode[]> = {};
  for (const n of nodes) {
    (out[n.swimlane] ||= []).push(n);
  }
  return out;
}
