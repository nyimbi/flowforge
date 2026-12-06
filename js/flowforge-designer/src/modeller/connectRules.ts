/** Connection refusal rules for the modeller (M4 U4-4). */

export interface ConnectContext {
  fromKind: string;
  toKind: string;
  existingEdges: { from: string; to: string; event?: string }[];
  event?: string;
}

export function canConnect(ctx: ConnectContext): { ok: boolean; reason?: string } {
  if (ctx.fromKind === "terminal_success" || ctx.fromKind === "terminal_fail") {
    return { ok: false, reason: "cannot connect from a terminal state" };
  }
  if (ctx.event && ctx.existingEdges.some((edge) => edge.event === ctx.event)) {
    return { ok: false, reason: "duplicate event" };
  }
  if (ctx.toKind === "parallel_join" && ctx.existingEdges.some((e) => e.to === ctx.toKind)) {
    // allow multiple incoming to join
  }
  return { ok: true };
}
