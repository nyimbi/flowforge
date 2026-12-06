/** U5-9: the designer embeds the host overview when `runtime` is supplied. */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Designer } from "../src/Designer.js";
import { sampleWorkflow } from "../src/fixtures.js";
import { createDesignerStore } from "../src/store.js";

const overviewPayload = {
  stats: { active_instances: 12, error_instances: 3, outbox_backlog: 1 },
  workflow: {
    key: "claim",
    active_instances: 4,
    error_instances: 1,
    instances_by_state: { in_review: 3, submitted: 1 },
  },
};

function fetchStub(seen: string[]) {
  return (async (url: string) => {
    seen.push(url);
    return new Response(JSON.stringify(overviewPayload), { status: 200 });
  }) as unknown as typeof fetch;
}

describe("designer overview embed (U5-9)", () => {
  it("renders the host summary when a runtime is passed", async () => {
    const seen: string[] = [];
    const store = createDesignerStore({ workflow: sampleWorkflow() });
    const runtime = {
      baseUrl: "https://ops.example/flowforge",
      workflowKey: "claim",
      fetch: fetchStub(seen),
    };
    render(<Designer store={store} withReactFlow={false} runtime={runtime} />);

    // The old overview is not there until the tab is opened.
    expect(screen.queryByTestId("runtime-overview")).toBeNull();
    fireEvent.click(screen.getByTestId("tab-overview"));

    expect(await screen.findByTestId("runtime-overview")).toBeTruthy();
    expect(screen.getByTestId("overview-active")).toHaveTextContent("4");
    expect(screen.getByTestId("overview-failed")).toHaveTextContent("1");
    expect(screen.getByTestId("overview-state-in_review")).toHaveTextContent("3");
    expect(screen.getByTestId("overview-scope")).toHaveTextContent("Counts cover this workflow");
    expect(seen).toEqual(["https://ops.example/flowforge/api/overview?workflow_key=claim"]);
  });

  it("keeps the old view when no runtime is passed", () => {
    const store = createDesignerStore({ workflow: sampleWorkflow() });
    render(<Designer store={store} withReactFlow={false} />);
    expect(screen.queryByTestId("tab-overview")).toBeNull();
    expect(screen.queryByTestId("runtime-overview")).toBeNull();
    // The non-overview tabs still render, so the designer is usable.
    expect(screen.getByTestId("tab-validation")).toBeTruthy();
  });

  it("an explicit summary takes precedence over the runtime fetch", async () => {
    const stub: typeof fetch = fetchStub([]);
    const fetchMock = vi.fn(stub) as unknown as typeof fetch;
    const store = createDesignerStore({ workflow: sampleWorkflow() });
    render(
      <Designer
        store={store}
        withReactFlow={false}
        runtime={{ baseUrl: "https://ops.example", fetch }}
        runtimeSummary={{
          scope: "tenant",
          activeInstances: 99,
          failedFires: 0,
          pendingTimers: null,
          instancesByState: null,
          asOf: "2026-12-06T00:00:00Z",
        }}
      />,
    );
    fireEvent.click(screen.getByTestId("tab-overview"));
    expect(screen.getByTestId("overview-active")).toHaveTextContent("99");
    expect(screen.getByTestId("overview-scope")).toHaveTextContent("every workflow in this tenant");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
