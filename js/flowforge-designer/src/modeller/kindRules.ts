/** Kind-specific validation badges (M4 U4-5). */

export interface KindIssue {
  code: string;
  message: string;
}

export function checkKind(state: Record<string, unknown>, formIds: Set<string> = new Set()): KindIssue[] {
  const issues: KindIssue[] = [];
  if (state.kind === "parallel_fork" && Number(state.outgoing_count ?? 0) < 2) {
    issues.push({ code: "fork_needs_two", message: "parallel_fork needs at least two outgoing branches" });
  }
  if (state.kind === "parallel_join" && Number(state.incoming_count ?? 0) < 2) {
    issues.push({ code: "join_needs_two", message: "parallel_join needs at least two incoming branches" });
  }
  if (state.kind === "timer") {
    const seconds = Number(state.timer_seconds ?? 0);
    if (!Number.isFinite(seconds) || seconds < 1) {
      issues.push({ code: "timer_seconds", message: "Timer needs a duration of at least 1 second." });
    }
  }
  if (state.kind === "subworkflow" && !state.subworkflow_key) {
    issues.push({ code: "subworkflow_key", message: "Subworkflow needs a definition key." });
  }
  if (state.kind === "signal_wait" && !state.signal_name) {
    issues.push({ code: "signal_name", message: "Signal wait needs a signal name." });
  }
  if (state.kind === "manual_review" && state.form_spec_id && !formIds.has(String(state.form_spec_id))) {
    issues.push({ code: "form_spec_id", message: `Form "${state.form_spec_id}" does not exist.` });
  }
  return issues;
}
