/** U5-8: data fetching, filters and confirm steps for ops-console views. */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ActionButton,
  ForceTransitionAction,
  InstanceDetailView,
  InstancesView,
  OverviewView,
  StuckView,
  TasksView,
} from "../src/views";

afterEach(cleanup);

const jsonResponse = (body: unknown) => (async () => ({
  ok: true, status: 200, json: async () => body,
})) as unknown as typeof fetch;

describe("ops-console views", () => {
  it("renders throughput and breach rate", async () => {
    render(<OverviewView stats={{
      active_instances: 4, error_instances: 1, outbox_backlog: 2,
      throughput_24h: 200, breach_24h: 5,
    }} />);
    expect(screen.getByText("200")).toBeTruthy();
    expect(screen.getByText("2.5%")).toBeTruthy();
  });

  it("fetches tasks with status and scope filters", async () => {
    const fetchImpl = vi.fn(jsonResponse({ items: [{ id: "t1", status: "open", state: "review" }] }));
    render(<TasksView fetchImpl={fetchImpl} />);
    await waitFor(() => expect(screen.getByText("t1")).toBeTruthy());
    expect(fetchImpl.mock.calls[0][0]).toBe("/tasks?status=open&scope=group");
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "claimed" } });
    await waitFor(() => expect(fetchImpl).toHaveBeenCalledWith(
      "/tasks?status=claimed&scope=group", { headers: { accept: "application/json" } },
    ));
    fireEvent.change(screen.getByLabelText("Scope"), { target: { value: "mine" } });
    await waitFor(() => expect(fetchImpl).toHaveBeenCalledWith(
      "/tasks?status=claimed&scope=mine", { headers: { accept: "application/json" } },
    ));
  });

  it("fetches stuck instances and instance lists", async () => {
    const stuckFetch = vi.fn(jsonResponse({ items: [{
      instance_id: "i1", def_key: "d", state: "review",
      idle_seconds: 90000, threshold_seconds: 86400,
    }] }));
    const instanceFetch = vi.fn(jsonResponse({ items: [
      { instance_id: "i2", def_key: "d", state: "done" },
    ] }));
    render(<StuckView fetchImpl={stuckFetch} />);
    render(<InstancesView fetchImpl={instanceFetch} />);
    await waitFor(() => expect(screen.getByText("i1")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("i2")).toBeTruthy());
    expect(stuckFetch.mock.calls[0][0]).toBe("/ops/stuck");
    expect(instanceFetch.mock.calls[0][0]).toBe("/ops/instances");
  });

  it("opens an action confirmation before applying", () => {
    const onConfirm = vi.fn();
    render(<ActionButton label="Retry" onConfirm={onConfirm} />);
    fireEvent.click(screen.getByText("Retry"));
    expect(onConfirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Confirm"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("force transition requires a typed target and a 10-character reason", () => {
    const onConfirm = vi.fn();
    render(<ForceTransitionAction targetStates={["approved"]} onConfirm={onConfirm} />);
    fireEvent.click(screen.getByText("Force transition"));
    const apply = screen.getByText("Apply force transition") as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Target state (type to confirm)"), {
      target: { value: "approved" },
    });
    fireEvent.change(screen.getByLabelText("Reason (at least 10 characters)"), {
      target: { value: "short" },
    });
    expect(apply.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Reason (at least 10 characters)"), {
      target: { value: "operator approved the result" },
    });
    expect(apply.disabled).toBe(false);
    fireEvent.click(apply);
    expect(onConfirm).toHaveBeenCalledWith({
      to_state: "approved", reason: "operator approved the result",
    });
  });

  it("instance detail exposes the force transition control", () => {
    render(<InstanceDetailView
      instance={{ instance_id: "i1", def_key: "d", state: "review" }}
      targetStates={["approved"]}
    />);
    expect(screen.getByText("Force transition")).toBeTruthy();
  });
});
