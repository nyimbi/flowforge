/** Align and distribute (M4 U4-8). */

export type Node = { id: string; x: number; y: number; w: number; h: number };

export function alignLeft(nodes: Node[]): Node[] {
  const minX = Math.min(...nodes.map((n) => n.x));
  return nodes.map((n) => ({ ...n, x: minX }));
}

export function alignTop(nodes: Node[]): Node[] {
  const minY = Math.min(...nodes.map((n) => n.y));
  return nodes.map((n) => ({ ...n, y: minY }));
}

export function distributeHorizontal(nodes: Node[]): Node[] {
  if (nodes.length < 3) return nodes;
  const sorted = [...nodes].sort((a, b) => a.x - b.x);
  const first = sorted[0];
  const last = sorted[sorted.length - 1];
  const gap = (last.x - first.x) / (sorted.length - 1);
  return sorted.map((n, i) => ({ ...n, x: first.x + gap * i }));
}
