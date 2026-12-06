/** Real AI draft panel that shows a proposal as a diff (M6 U6-7). */

import { useState, type JSX } from "react";
import { DiffViewer } from "./DiffViewer.js";
import { canApply, applyAsOneUndoStep, type DraftOutcomeView } from "./aiPanel.js";
import type { WorkflowDef } from "./types.js";

export interface AiPanelProps {
  current: WorkflowDef;
  onApply: (next: WorkflowDef) => void;
  onDraft: (description: string) => Promise<DraftOutcomeView>;
}

export const AiPanel = ({ current, onApply, onDraft }: AiPanelProps): JSX.Element => {
  const [description, setDescription] = useState("");
  const [proposal, setProposal] = useState<DraftOutcomeView | null>(null);
  const [loading, setLoading] = useState(false);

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
        onChange={(e) => setDescription(e.target.value)}
        minLength={10}
        maxLength={4000}
      />
      <span role="status">{loading ? "Drafting…" : String(description.length) + "/4000"}</span>
      <button type="button" onClick={draft} disabled={description.length < 10}>Draft</button>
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
    </section>
  );
};
