/** U6-7: AI draft panel named tests (diff, one-step apply, shared lint fixture). */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import fixture from "../../../tests/cross_runtime/fixtures/lint_cases.json";

import {
  AiPanel,
  applyAsOneUndoStep,
  canApply,
  lintFixMatchesPython,
  lintIssues,
  type DraftOutcomeView,
} from "../src/aiPanel";
import type { WorkflowDef } from "../src/types";

const current: WorkflowDef = {
  id: "wf", name: "Current", version: 1, initial_state: "a", terminal_states: ["b"],
  states: [
    { id: "a", name: "A", kind: "automatic" },
    { id: "b", name: "B", kind: "terminal_success" },
  ],
  transitions: [{ id: "t1", from: "a", to: "b", event: "go" }],
};

const proposal: WorkflowDef = {
  ...current,
  states: [...current.states, { id: "c", name: "C", kind: "manual_review" }],
};

const outcome = (errors: string[]): DraftOutcomeView => ({
  proposal, model: "m", prompt_sha256: "h",
  validation: { errors, warnings: [] },
});

const setup = (result: DraftOutcomeView, enabled = true) => {
  const onApply = vi.fn();
  render(
    <AiPanel
      current={current}
      onApply={onApply}
      onDraft={async () => result}
      enabled={enabled}
    />,
  );
  fireEvent.change(screen.getByLabelText("Describe the workflow"), {
    target: { value: "a workflow that handles claims" },
  });
  fireEvent.click(screen.getByText("Draft"));
  return onApply;
};

describe("aiPanel (U6-7)", () => {
  it("apply_disabled_on_errors", async () => {
    setup(outcome(["bad"]));
    await screen.findByText("Apply");
    expect((screen.getByText("Apply") as HTMLButtonElement).disabled).toBe(true);
    expect(canApply(outcome(["bad"]))).toBe(false);
  });

  it("apply_is_one_undo_step", async () => {
    const onApply = setup(outcome([]));
    await screen.findByText("Apply");
    fireEvent.click(screen.getByText("Apply"));
    expect(onApply).toHaveBeenCalledTimes(1);
    expect(onApply.mock.calls[0][0]).toEqual(proposal);
    expect(applyAsOneUndoStep(outcome([]), current)).toEqual(proposal);
  });

  it("lint_fix_matches_python", () => {
    const cases = (fixture as { cases?: unknown }).cases ?? fixture;
    expect(lintFixMatchesPython(
      ["timer_seconds", "signal_name"], cases as never,
    )).toBe(true);
    expect(lintIssues({ kind: "timer" })).toEqual(["timer_seconds"]);
    expect(lintIssues({ kind: "signal_wait" })).toEqual(["signal_name"]);
  });

  it("hides when disabled", () => {
    const { container } = render(
      <AiPanel current={current} onApply={vi.fn()} onDraft={async () => outcome([])} enabled={false} />,
    );
    expect(container.firstChild).toBeNull();
  });
});
