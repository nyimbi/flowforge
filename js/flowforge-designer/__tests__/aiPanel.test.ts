import { describe, it, expect } from "vitest";
import fixture from "../../../tests/cross_runtime/fixtures/lint_cases.json";
import { canApply, applyAsOneUndoStep, lintFixMatchesPython } from "../src/aiPanel";

const outcome = (errors: string[]) => ({ proposal: { key: "x" }, model: "m", prompt_sha256: "h", validation: { errors, warnings: [] } });

describe("aiPanel", () => {
  it("apply_disabled_on_errors", () => {
    expect(canApply(outcome(["bad"]))).toBe(false);
    expect(canApply(outcome([]))).toBe(true);
  });
  it("apply_is_one_undo_step", () => {
    expect(applyAsOneUndoStep(outcome([]), { key: "old" })).toEqual({ key: "x" });
    expect(applyAsOneUndoStep(outcome(["bad"]), { key: "old" })).toEqual({ key: "old" });
  });
  it("lint_fix_matches_python", () => {
    const cases = (fixture as any).cases ?? fixture;
    expect(lintFixMatchesPython(["timer_seconds", "signal_name"], cases)).toBe(true);
  });
});
