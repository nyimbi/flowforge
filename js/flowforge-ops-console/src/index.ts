/** Ops console view models (M5). */

export interface StuckItem {
  instance_id: string;
  def_key: string;
  state: string;
  idle_seconds: number;
  threshold_seconds: number;
}

export function stuckSummary(items: StuckItem[]): { count: number; worst: number } {
  return {
    count: items.length,
    worst: items.reduce((max, item) => Math.max(max, item.idle_seconds), 0),
  };
}
