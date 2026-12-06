/** U5-8: instance detail tabs, per-state metrics, events and wired actions. */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InstanceDetailTabs } from "../src/views";

afterEach(cleanup);

const instance = { instance_id: "i1", def_key: "claim", state: "review" };

function fakeFetch(routes: Record<string, unknown>): typeof fetch {
  return (async (url: string) => {
    const body = routes[url] ?? { items: [] };
    return { ok: true, status: 200, json: async () => body };
  }) as unknown as typeof fetch;
}

describe("instance detail", () => {
  it("has summary, process and instance tabs", () => {
    render(<InstanceDetailTabs instance={instance} fetchImpl={fakeFetch({})} />);
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "summary", "process", "instance",
    ]);
    expect(screen.getByRole("tabpanel", { name: "summary" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "summary" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("Current state")).toBeTruthy();
  });

  it("shows per-state dwell and breach rate in Process", async () => {
    const fetchImpl = fakeFetch({
      "/ops/instances/i1/process": {
        items: [{ state: "review", dwell_seconds: 3600, breach_rate: 12.5 }],
      },
    });
    render(<InstanceDetailTabs instance={instance} fetchImpl={fetchImpl} />);
    fireEvent.click(screen.getByRole("tab", { name: "process" }));
    await waitFor(() => expect(screen.getByText("3600")).toBeTruthy());
    expect(screen.getByText("12.5%")).toBeTruthy();
  });

  it("shows events, current state and timers in Instance", async () => {
    const fetchImpl = fakeFetch({
      "/instances/i1/events/snapshot": {
        state: "review",
        timers: [{ event: "sla_breach", due_at: "2026-12-06T12:00:00Z" }],
      },
      "/flowforge/dashboard/api/audit?subject_id=i1": {
        items: [{ seq: 4, kind: "wf.review.entered", occurred_at: "2026-12-06T11:00:00Z" }],
      },
    });
    render(<InstanceDetailTabs instance={instance} fetchImpl={fetchImpl} />);
    fireEvent.click(screen.getByRole("tab", { name: "instance" }));
    await waitFor(() => expect(screen.getAllByText("review").length).toBeGreaterThan(0));
    expect(screen.getByText("Timer: sla_breach")).toBeTruthy();
    expect(screen.getByText("wf.review.entered")).toBeTruthy();
  });

  it("wires operator action confirmations to ops endpoints", async () => {
    const fetchImpl = vi.fn(fakeFetch({}));
    render(<InstanceDetailTabs instance={instance} fetchImpl={fetchImpl} />);
    fireEvent.click(screen.getByText("Suspend"));
    expect(fetchImpl).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Confirm"));
    await waitFor(() => expect(fetchImpl).toHaveBeenCalledWith(
      "/ops/instances/i1/suspend",
      expect.objectContaining({ method: "POST" }),
    ));
    const init = fetchImpl.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)["Idempotency-Key"])
      .toBe("/ops/instances/i1/suspend:i1");
  });

  it("requires typed target and long reason for force transition", () => {
    const onForceTransition = vi.fn();
    render(<InstanceDetailTabs
      instance={instance}
      fetchImpl={fakeFetch({})}
      targetStates={["approved"]}
      onForceTransition={onForceTransition}
    />);
    fireEvent.click(screen.getByText("Force transition"));
    const apply = screen.getByText("Apply force transition") as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Target state (type to confirm)"), {
      target: { value: "approved" },
    });
    fireEvent.change(screen.getByLabelText("Reason (at least 10 characters)"), {
      target: { value: "reviewed and approved" },
    });
    fireEvent.click(apply);
    expect(onForceTransition).toHaveBeenCalledWith({
      to_state: "approved", reason: "reviewed and approved",
    });
  });
});
