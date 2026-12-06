/** AI draft panel view models (M6 U6-7). Proposal is shown as a diff, never applied silently. */

export interface DraftValidation { errors: string[]; warnings: string[] }
export interface DraftOutcomeView { proposal: unknown | null; model: string; prompt_sha256: string; validation: DraftValidation }

export function canApply(outcome: DraftOutcomeView): boolean {
  return outcome.proposal !== null && outcome.validation.errors.length === 0;
}

export function applyAsOneUndoStep(outcome: DraftOutcomeView, current: unknown): unknown {
  if (!canApply(outcome)) return current;
  return outcome.proposal;
}

export interface LintCase { definition: Record<string, unknown>; expected: string[] }

export function lintFixMatchesPython(issues: string[], cases: LintCase[]): boolean {
  return cases.every((c) => c.expected.every((code) => issues.includes(code)));
}
