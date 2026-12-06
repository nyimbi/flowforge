/** U4-6: keyboard commands are wired into the Designer. */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Designer } from "../src/Designer";
import { createDesignerStore } from "../src/store";
import { sampleWorkflow } from "../src/fixtures";

afterEach(cleanup);

function selectViaPalette(id: string) {
  fireEvent.click(screen.getByTestId("command-palette-open"));
  fireEvent.change(screen.getByTestId("command-palette-input"), {
    target: { value: `Select state: ${id}` },
  });
  fireEvent.click(screen.getByTestId(`command-state-${id}`));
}

function mount() {
  const store = createDesignerStore({ workflow: sampleWorkflow() });
  render(<Designer store={store} withReactFlow={false} />);
  fireEvent.click(screen.getByTestId("tab-canvas"));
  return store;
}

describe("keyboard wiring", () => {
  it("help panel lists every drag action", () => {
    mount();
    const help = screen.getByTestId("keyboard-help");
    fireEvent.click(help.querySelector("summary")!);
    const text = help.textContent ?? "";
    for (const command of ["Add state", "Connect", "Splice edge", "Move 20px", "Move 100px", "Cancel", "Delete", "Undo", "Command palette"]) {
      expect(text).toContain(command);
    }
  });

  it("Enter adds a state and announces it", () => {
    const store = mount();
    const before = store.getState().workflow.states.length;
    fireEvent.keyDown(window, { key: "Enter" });
    expect(store.getState().workflow.states.length).toBe(before + 1);
    expect(screen.getByTestId("keyboard-status").textContent).toContain("State added");
  });

  it("arrow keys move the selected node and announce the step", () => {
    const store = mount();
    const state = store.getState().workflow.states[0];
    store.setState({
      nodes: { ...store.getState().nodes, [state.id]: { position: { x: 0, y: 0 } } },
    });
    selectViaPalette(state.id);
    const before = store.getState().nodes[state.id]?.position?.x ?? 0;
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect((store.getState().nodes[state.id]?.position?.x ?? 0) - before).toBe(20);
    expect(screen.getByTestId("keyboard-status").textContent).toContain("Moved selection 20px");
  });

  it("c starts a connect and Escape clears selection", () => {
    const store = mount();
    const state = store.getState().workflow.states[0];
    selectViaPalette(state.id);
    fireEvent.keyDown(window, { key: "c" });
    expect(screen.getByTestId("keyboard-status").textContent).toContain("Connect from");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByTestId("status-selection").textContent).toContain("Selection:");
  });

  it("Delete removes the selected state", () => {
    const store = mount();
    const state = store.getState().workflow.states[0];
    selectViaPalette(state.id);
    const before = store.getState().workflow.states.length;
    fireEvent.keyDown(window, { key: "Delete" });
    expect(store.getState().workflow.states.length).toBe(before - 1);
  });

  it("S splices the selected transition and announces it", () => {
    const store = mount();
    const transition = store.getState().workflow.transitions[0];
    fireEvent.click(screen.getByTestId(`canvas-transition-${transition.id}`));
    const before = store.getState().workflow.transitions.length;
    fireEvent.keyDown(window, { key: "s" });
    expect(store.getState().workflow.transitions.length).toBe(before + 1);
    expect(screen.getByTestId("keyboard-status").textContent).toContain("Spliced");
  });
});
