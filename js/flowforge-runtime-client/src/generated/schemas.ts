// Generated from flowforge-fastapi OpenAPI components; do not edit by hand.
// Run `pnpm --filter @flowforge/runtime-client gen:schemas` to regenerate.

import { z } from "zod";

export const defSummarySchema = z.object({
  "initial_state": z.string(),
  "key": z.string(),
  "states": z.array(z.string()),
  "subject_kind": z.string(),
  "version": z.string(),
}).strict();

export const listDefsResponseSchema = z.object({
  "defs": z.array(defSummarySchema),
}).strict();

export const instanceViewSchema = z.object({
  "context": z.record(z.string(), z.unknown()),
  "created_entities": z.array(z.tuple([z.string(), z.record(z.string(), z.unknown())])),
  "def_key": z.string(),
  "def_version": z.string(),
  "history": z.array(z.string()),
  "id": z.string(),
  "saga": z.array(z.record(z.string(), z.unknown())),
  "state": z.string(),
}).strict();

export const fireBlockedViewSchema = z.object({
  "available_events": z.array(z.string()).optional(),
  "event": z.string(),
  "gate_denials": z.array(z.record(z.string(), z.unknown())).optional(),
  "reason": z.string(),
  "state": z.string(),
}).strict();

export const fireResultViewSchema = z.object({
  "audit_event_kinds": z.array(z.string()),
  "blocked": fireBlockedViewSchema.nullable().optional(),
  "instance": instanceViewSchema,
  "matched_transition_id": z.string().nullable(),
  "new_state": z.string(),
  "outbox_kinds": z.array(z.string()),
  "terminal": z.boolean(),
}).strict();

export const nextTransitionViewSchema = z.object({
  "event": z.string(),
  "from_state": z.string(),
  "gates": z.array(z.record(z.string(), z.unknown())).optional(),
  "id": z.string(),
  "to_state": z.string(),
}).strict();

export const nextEventsViewSchema = z.object({
  "available_events": z.array(z.string()),
  "instance_id": z.string(),
  "state": z.string(),
  "terminal": z.boolean(),
  "transitions": z.array(nextTransitionViewSchema),
}).strict();

export const validateResponseSchema = z.object({
  "errors": z.array(z.string()),
  "ok": z.boolean(),
  "warnings": z.array(z.string()),
}).strict();

export type DefSummary = z.infer<typeof defSummarySchema>;
export type ListDefsResponse = z.infer<typeof listDefsResponseSchema>;
export type InstanceView = z.infer<typeof instanceViewSchema>;
export type FireBlockedView = z.infer<typeof fireBlockedViewSchema>;
export type FireResultView = z.infer<typeof fireResultViewSchema>;
export type NextTransitionView = z.infer<typeof nextTransitionViewSchema>;
export type NextEventsView = z.infer<typeof nextEventsViewSchema>;
export type ValidateResponse = z.infer<typeof validateResponseSchema>;
