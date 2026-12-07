import { describe, expect, it } from "vitest";
import { fire, replay, selectTransition, stateHash, type WorkflowDefLike } from "../src/index";

const definition: WorkflowDefLike = {
  key: "parity",
  initial_state: "a",
  states: [
    { name: "a", kind: "automatic" },
    { name: "b", kind: "manual_review" },
    { name: "c", kind: "terminal_success" },
  ],
  transitions: [
    { id: "t1", event: "go", from_state: "a", to_state: "b", priority: 0 },
    { id: "t0", event: "go", from_state: "a", to_state: "c", priority: 1 },
    { id: "t2", event: "done", from_state: "b", to_state: "c" },
  ],
};

describe("typescript engine", () => {
  it("selects priority then id deterministically", () => {
    expect(selectTransition(definition, "a", "go")?.id).toBe("t0");
    expect(fire(definition, "a", "go")).toEqual({ state: "c", transitionId: "t0", blocked: false });
  });

  it("blocks when no transition matches", () => {
    expect(fire(definition, "c", "go")).toEqual({ state: "c", transitionId: null, blocked: true });
  });

  it("replays an event sequence", () => {
    const simple: WorkflowDefLike = {
      ...definition,
      transitions: definition.transitions.filter((transition) => transition.id !== "t0"),
    };
    expect(replay(simple, ["go", "done"])).toEqual({
      state: "c", transitionId: "t2", blocked: false,
    });
  });

  it("produces stable state hashes", () => {
    expect(stateHash("c", "t2")).toBe(stateHash("c", "t2"));
    expect(stateHash("c", "t2")).not.toBe(stateHash("c", "t1"));
  });
});
