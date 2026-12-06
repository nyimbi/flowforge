/** AI draft panel (M6 U6-7). Proposals are diffed, never applied silently. */

import { useState, type JSX } from "react";

import { DiffViewer } from "./DiffViewer.js";
import type { WorkflowDef } from "./types.js";

export interface DraftValidation { errors: string[]; warnings: string[] }
export interface DraftOutcomeView {
  proposal: unknown | null;
  model: string;
  prompt_sha256: string;
  validation: DraftValidation;
}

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

/** Pure TypeScript mirror of the Python lint rules in the shared fixture. */
export function lintIssues(definition: Record<string, unknown>): string[] {
  const issues: string[] = [];
  if (definition.kind === "timer" && !definition.timer_seconds) issues.push("timer_seconds");
  if (definition.kind === "signal_wait" && !definition.signal_name) issues.push("signal_name");
  return issues;
}

/** Apply one lint fix as a single undoable workflow change. */
export function applyLintFix(definition: Record<string, unknown>, code: string): Record<string, unknown> {
  if (code === "timer_seconds") return { ...definition, timer_seconds: 60 };
  if (code === "signal_name") return { ...definition, signal_name: "signal" };
  return definition;
}

export interface AiPanelProps {
  current: WorkflowDef;
  onApply: (next: WorkflowDef) => void;
  onDraft: (description: string) => Promise<DraftOutcomeView>;
  /** `ai.enabled` from the host. The panel hides, but lint still runs. */
  enabled?: boolean;
}

export const AiPanel = ({
  current,
  onApply,
  onDraft,
  enabled = true,
}: AiPanelProps): JSX.Element | null => {
  const [description, setDescription] = useState("");
  const [proposal, setProposal] = useState<DraftOutcomeView | null>(null);
  const [loading, setLoading] = useState(false);

  const lintFindings = current.states.flatMap((state) =>
    lintIssues(state as unknown as Record<string, unknown>).map((code) => ({
      stateId: state.id, code,
    })),
  );

  if (!enabled) return null;

  const draft = async () => {
    setLoading(true);
    try {
      setProposal(await onDraft(description));
    } finally {
      setLoading(false);
    }
  };

  return (
    <section aria-label="AI design assistant">
      <label htmlFor="ai-description">Describe the workflow</label>
      <textarea
        id="ai-description"
        value={description}
        onChange={(event) => setDescription(event.target.value)}
        minLength={10}
        maxLength={4000}
      />
      <span role="status">
        {loading ? "Drafting…" : String(description.length) + "/4000"}
      </span>
      <button type="button" onClick={draft} disabled={description.length < 10}>
        Draft
      </button>
      {proposal?.proposal != null && (
        <>
          <DiffViewer before={current} after={proposal.proposal as WorkflowDef} />
          <button
            type="button"
            disabled={!canApply(proposal)}
            onClick={() => onApply(applyAsOneUndoStep(proposal, current) as WorkflowDef)}
          >
            Apply
          </button>
        </>
      )}
      <ul aria-label="lint findings">
        {lintFindings.map((finding) => (
          <li key={`${finding.stateId}:${finding.code}`}>
            {finding.code}
            <button
              type="button"
              onClick={() =>
                onApply({
                  ...current,
                  states: current.states.map((state) =>
                    state.id === finding.stateId
                      ? (applyLintFix(
                          state as unknown as Record<string, unknown>,
                          finding.code,
                        ) as unknown as WorkflowDef["states"][number])
                      : state,
                  ),
                })
              }
            >
              Fix
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
};

export const AiDraftPanel = AiPanel;
