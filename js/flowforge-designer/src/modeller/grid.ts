/** Snap helpers (M4 U4-3). */

export function snap(value: number, grid: number = 20): number {
  return Math.round(value / grid) * grid;
}

export function snapPoint(p: { x: number; y: number }, grid: number = 20): { x: number; y: number } {
  return { x: snap(p.x, grid), y: snap(p.y, grid) };
}
