/** Automated screen-reader prerequisites (P5). Human SR pass stays unrun. */

import { cleanup, render } from "@testing-library/react";
import * as React from "react";
import { afterEach, describe, expect, it } from "vitest";

import {
  InstanceDetailView,
  InstancesView,
  OverviewView,
  StuckView,
  TasksView,
} from "../src/views";

afterEach(cleanup);

const emptyFetch = (async () => ({
  ok: true,
  status: 200,
  json: async () => ({ items: [] }),
})) as unknown as typeof fetch;

function assertScreenReaderPrerequisites(container: HTMLElement): void {
  const controls = Array.from(container.querySelectorAll("button, select, input, a[href]"));
  for (const control of controls) {
    const labelled = control.getAttribute("aria-label")
      || control.getAttribute("aria-labelledby")
      || (control as HTMLInputElement).labels?.[0]?.textContent
      || control.textContent;
    expect(labelled && labelled.trim().length > 0).toBe(true);
  }
  for (const heading of Array.from(container.querySelectorAll("h1, h2, h3"))) {
    expect(heading.textContent?.trim()).toBeTruthy();
  }
  for (const table of Array.from(container.querySelectorAll("table"))) {
    expect(table.querySelector("caption")?.textContent?.trim()).toBeTruthy();
    for (const cell of Array.from(table.querySelectorAll("thead th"))) {
      expect(cell.getAttribute("scope")).toBe("col");
    }
  }
  expect(container.querySelectorAll('[tabindex]:not([tabindex="-1"])')).toHaveLength(0);
}

describe("screen-reader prerequisites", () => {
  it("overview exposes a labelled table and a single heading hierarchy", () => {
    const { container } = render(
      <OverviewView stats={{ active_instances: 4, error_instances: 1, outbox_backlog: 2 }} />,
    );
    assertScreenReaderPrerequisites(container);
    expect(container.querySelectorAll("h1")).toHaveLength(0);
  });

  it("tasks exposes labelled controls and a live status region", () => {
    const { container } = render(<TasksView fetchImpl={emptyFetch} />);
    assertScreenReaderPrerequisites(container);
    expect(container.querySelector('[role="status"]')?.textContent).toContain("tasks");
  });

  it("instance lists expose captions and scoped headers", () => {
    assertScreenReaderPrerequisites(render(<InstancesView fetchImpl={emptyFetch} />).container);
    assertScreenReaderPrerequisites(render(<StuckView fetchImpl={emptyFetch} />).container);
    assertScreenReaderPrerequisites(render(
      <InstanceDetailView instance={{ instance_id: "i1", def_key: "d", state: "review" }} />,
    ).container);
  });
});
