import type { ExecutionPolicy, RetryPolicy } from "./workflow_def.js";

/**
 * The execution policy an effect's envelope carries.
 *
 * Mirrors `flowforge.engine.fire._execution_for`: the effect's `retry` fields
 * override the workflow `execution` fields they set, and the rest carry through.
 * Returns undefined when neither side sets anything.
 */
export function resolveExecutionPolicy(
  workflow: ExecutionPolicy | undefined,
  retry: RetryPolicy | undefined,
): ExecutionPolicy | undefined {
  const merged: Record<string, unknown> = { ...(workflow ?? {}) };
  for (const [key, value] of Object.entries(retry ?? {})) {
    if (value !== undefined) merged[key] = value;
  }
  return Object.keys(merged).length > 0 ? (merged as ExecutionPolicy) : undefined;
}
