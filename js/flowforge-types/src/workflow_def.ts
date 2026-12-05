// Generated from workflow_def.schema.json — do not edit by hand.
// Run `pnpm gen` to regenerate.

export interface WorkflowDef {
  key: string;
  version: string;
  subject_kind: string;
  initial_state: string;
  metadata?: {
    [k: string]: unknown;
  };
  execution?: ExecutionPolicy;
  /**
   * @minItems 1
   */
  states: [State, ...State[]];
  transitions?: Transition[];
  escalations?: Escalation[];
  triggers?: Trigger[];
}
export interface ExecutionPolicy {
  max_attempts?: number;
  backoff_seconds?: number;
  timeout_seconds?: number | null;
  delay_seconds?: number;
  backoff_multiplier?: number | null;
  max_backoff_seconds?: number;
  jitter?: number;
}
export interface State {
  name: string;
  kind:
    | "manual_review"
    | "automatic"
    | "parallel_fork"
    | "parallel_join"
    | "parallel_map"
    | "hibernate"
    | "timer"
    | "signal_wait"
    | "subworkflow"
    | "terminal_success"
    | "terminal_fail";
  swimlane?: string;
  form_spec_id?: string;
  documents?: {}[];
  sla?: Sla;
  subworkflow_key?: string;
  fork_items_expr?: string;
  hibernate_seconds?: number;
  timer_seconds?: number;
  signal_name?: string;
  subworkflow_input?: {};
  subworkflow_output?: {};
  subworkflow_close?: "terminate" | "abandon" | "request_cancel";
  subworkflow_timeout_seconds?: number | null;
}
export interface Sla {
  warn_pct?: number;
  breach_seconds?: number;
  pause_aware?: boolean;
  clock?: "calendar" | "business";
  calendar_key?: string | null;
}
export interface Transition {
  id: string;
  event: string;
  from_state: string;
  to_state: string;
  priority?: number;
  guards?: Guard[];
  gates?: Gate[];
  effects?: Effect[];
}
export interface Guard {
  kind: "expr";
  expr?: unknown;
}
export interface Gate {
  kind:
    | "permission"
    | "documents_complete"
    | "checklist_complete"
    | "approval"
    | "co_signature"
    | "compliance"
    | "custom_webhook"
    | "expr";
  permission?: string;
  policy?: string;
  tier?: number;
  expr?: unknown;
  subject_kind?: string;
  subject_id?: string;
  task_kind?: string;
  ref?: string;
}
export interface Effect {
  kind:
    | "create_entity"
    | "update_entity"
    | "set"
    | "notify"
    | "audit"
    | "emit_signal"
    | "start_subworkflow"
    | "compensate"
    | "http_call"
    | "fork_items"
    | "hibernate"
    | "ai_call";
  entity?: string;
  target?: string;
  expr?: unknown;
  values?: {
    [k: string]: unknown;
  };
  template?: string;
  signal?: string;
  subworkflow_key?: string;
  compensation_kind?: string;
  url?: string;
  retry?: RetryPolicy;
  ai?: unknown;
}
export interface RetryPolicy {
  max_attempts?: number;
  backoff_seconds?: number;
  backoff_multiplier?: number;
  max_backoff_seconds?: number;
}
export interface Escalation {
  trigger: {
    kind: "sla_warn" | "sla_breach" | "manual";
    state?: string;
  };
  actions?: {
    kind: "notify" | "reassign" | "fire_event" | "create_ops_task";
    role?: string;
    template?: string;
    level?: number;
    after_seconds?: number;
    repeat?: boolean;
    [k: string]: unknown;
  }[];
  cooldown_seconds?: number;
  level?: number;
  after_seconds?: number;
  repeat?: boolean;
}
export interface Trigger {
  id: string;
  kind: "cron" | "interval" | "once";
  expr?: string | null;
  every_seconds?: number | null;
  at?: string | null;
  timezone?: string;
  misfire?: "fire_once" | "skip";
  misfire_grace_seconds?: number;
  enabled?: boolean;
  event?: string;
  payload?: {};
}
