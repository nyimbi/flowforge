// Generated from workflow_def.schema.json — do not edit by hand.
// Run `pnpm gen` to regenerate.

export interface WorkflowDef {
  escalations?: Escalation[];
  execution?: ExecutionPolicy;
  initial_state: string;
  key: string;
  metadata?: {
    [k: string]: unknown;
  };
  /**
   * @minItems 1
   */
  states: [State, ...State[]];
  subject_kind: string;
  transitions?: Transition[];
  triggers?: Trigger[];
  version: string;
}
export interface Escalation {
  actions?: {
    after_seconds?: number;
    kind: "notify" | "reassign" | "fire_event" | "create_ops_task";
    level?: number;
    repeat?: boolean;
    role?: string;
    template?: string;
    [k: string]: unknown;
  }[];
  after_seconds?: number;
  cooldown_seconds?: number;
  level?: number;
  repeat?: boolean;
  trigger: {
    kind: "sla_warn" | "sla_breach" | "manual";
    state?: string;
  };
}
export interface ExecutionPolicy {
  backoff_multiplier?: number | null;
  backoff_seconds?: number;
  delay_seconds?: number;
  jitter?: number;
  max_attempts?: number;
  max_backoff_seconds?: number;
  timeout_seconds?: number | null;
}
export interface State {
  /**
   * ai_call state configuration; validated by AiCallSpec at load time
   */
  ai?: {} | null;
  documents?: {}[];
  fork_items_expr?: string;
  form_spec_id?: string;
  hibernate_seconds?: number;
  kind:
    | "manual_review"
    | "automatic"
    | "parallel_fork"
    | "parallel_join"
    | "parallel_map"
    | "ai_call"
    | "hibernate"
    | "timer"
    | "signal_wait"
    | "subworkflow"
    | "terminal_success"
    | "terminal_fail";
  name: string;
  signal_name?: string;
  sla?: Sla;
  subworkflow_close?: "terminate" | "abandon" | "request_cancel";
  subworkflow_input?: {};
  subworkflow_key?: string;
  subworkflow_output?: {};
  subworkflow_timeout_seconds?: number | null;
  swimlane?: string;
  timer_seconds?: number;
}
export interface Sla {
  breach_seconds?: number;
  calendar_key?: string | null;
  clock?: "calendar" | "business";
  pause_aware?: boolean;
  warn_pct?: number;
}
export interface Transition {
  effects?: Effect[];
  event: string;
  from_state: string;
  gates?: Gate[];
  guards?: Guard[];
  id: string;
  priority?: number;
  to_state: string;
}
export interface Effect {
  ai?: unknown;
  compensation_kind?: string;
  entity?: string;
  expr?: unknown;
  hibernate_seconds?: number | null;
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
  retry?: RetryPolicy;
  signal?: string;
  subworkflow_key?: string;
  target?: string;
  template?: string;
  url?: string;
  values?: {
    [k: string]: unknown;
  };
}
export interface RetryPolicy {
  backoff_multiplier?: number;
  backoff_seconds?: number;
  max_attempts?: number;
  max_backoff_seconds?: number;
}
export interface Gate {
  evidence_key?: string | null;
  expr?: unknown;
  kind:
    | "permission"
    | "documents_complete"
    | "checklist_complete"
    | "approval"
    | "co_signature"
    | "compliance"
    | "custom_webhook"
    | "expr";
  m?: number | null;
  method?: "GET" | "POST";
  n?: number | null;
  permission?: string;
  policy?: string;
  projection_paths?: string[];
  ref?: string;
  regime?: string | null;
  signers?: string[];
  subject_id?: string;
  subject_kind?: string;
  task_kind?: string;
  tier?: number;
  timeout_seconds?: number;
  url?: string | null;
}
export interface Guard {
  expr?: unknown;
  kind: "expr";
}
export interface Trigger {
  at?: string | null;
  enabled?: boolean;
  event?: string;
  every_seconds?: number | null;
  expr?: string | null;
  id: string;
  kind: "cron" | "interval" | "once";
  misfire?: "fire_once" | "skip";
  misfire_grace_seconds?: number;
  payload?: {};
  timezone?: string;
}
