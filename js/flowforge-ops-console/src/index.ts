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

export interface QueueHealth {
  pending: number;
  inFlight: number;
  dead: number;
}

export interface Overview {
  active: number;
  terminal: number;
  queue: QueueHealth;
}

export function overviewFromCounts(active: number, terminal: number, queue: QueueHealth): Overview {
  return { active, terminal, queue };
}

export type OperatorAction = "retry" | "inspect" | "replay" | "open_instance";

export interface ActionRow {
  id: string;
  nextAction: OperatorAction;
}

export function actionFor(row: { status: string }): OperatorAction {
  if (row.status === "dead") return "retry";
  if (row.status === "pending") return "inspect";
  return "open_instance";
}

export * from "./realtime.js";

export * from "./views.js";
