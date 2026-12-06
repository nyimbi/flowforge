import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { AiPanel as AiDraftPanel } from "../src/AiDraftPanel";
import type { WorkflowDef } from "../src/types";

const current: WorkflowDef = {
  id: "wf", name: "Current", version: 1, initial_state: "a", terminal_states: ["b"],
  states: [{ id: "a", name: "A", kind: "automatic" }, { id: "b", name: "B", kind: "terminal_success" }],
  transitions: [{ id: "t1", from: "a", to: "b", event: "go" }],
};

const proposal: WorkflowDef = {
  ...current,
  states: [...current.states, { id: "c", name: "C", kind: "manual_review" }],
};

describe("AiDraftPanel integration", () => {
  it("drafts then applies proposal as one undo step", async () => {
    const onApply = vi.fn();
    render(
      <AiDraftPanel
        current={current}
        onApply={onApply}
        onDraft={async () => ({
          proposal, model: "m", prompt_sha256: "h",
          validation: { errors: [], warnings: [] },
        })}
      />
    );
    fireEvent.change(screen.getByLabelText("Describe the workflow"), { target: { value: "a workflow that handles claims" } });
    fireEvent.click(screen.getByText("Draft"));
    await waitFor(() => expect(screen.getByText("Apply")).toBeTruthy());
    fireEvent.click(screen.getByText("Apply"));
    expect(onApply).toHaveBeenCalledTimes(1);
    expect(onApply.mock.calls[0][0]).toEqual(proposal);
  });

  it("disables apply on validation errors", async () => {
    const onApply = vi.fn();
    render(
      <AiDraftPanel
        current={current}
        onApply={onApply}
        onDraft={async () => ({
          proposal, model: "m", prompt_sha256: "h",
          validation: { errors: ["bad"], warnings: [] },
        })}
      />
    );
    fireEvent.change(screen.getByLabelText("Describe the workflow"), { target: { value: "a workflow that handles claims" } });
    fireEvent.click(screen.getByText("Draft"));
    await waitFor(() => expect((screen.getByText("Apply") as HTMLButtonElement).disabled).toBe(true));
  });
});
