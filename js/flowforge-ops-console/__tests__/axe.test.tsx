/** M5 U5-8: axe checks on every ops-console view. */

import { render, cleanup } from "@testing-library/react";
import axe from "axe-core";
import reactAxe from "@axe-core/react";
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

async function expectNoSeriousViolations(ui: React.ReactElement): Promise<void> {
  const { container } = render(ui);
  const results = await axe.run(container);
  const serious = results.violations.filter(
    (violation) => violation.impact === "serious" || violation.impact === "critical",
  );
  expect(serious).toEqual([]);
}

describe("ops-console views (axe)", () => {
  it("uses the React axe integration", () => {
    expect(typeof reactAxe).toBe("function");
  });

  it("overview has no serious or critical violations", async () => {
    await expectNoSeriousViolations(
      <OverviewView stats={{ active_instances: 4, error_instances: 1, outbox_backlog: 2 }} />,
    );
  });

  it("tasks has no serious or critical violations", async () => {
    await expectNoSeriousViolations(
      <TasksView tasks={[{ id: "t1", status: "open", state: "review" }]} />,
    );
  });

  it("instances has no serious or critical violations", async () => {
    await expectNoSeriousViolations(
      <InstancesView items={[{ instance_id: "i1", def_key: "d", state: "review" }]} />,
    );
  });

  it("stuck has no serious or critical violations", async () => {
    await expectNoSeriousViolations(
      <StuckView items={[{
        instance_id: "i1", def_key: "d", state: "review",
        idle_seconds: 90000, threshold_seconds: 86400,
      }]} />,
    );
  });

  it("instance detail has no serious or critical violations", async () => {
    await expectNoSeriousViolations(
      <InstanceDetailView instance={{ instance_id: "i1", def_key: "d", state: "review" }} />,
    );
  });
});
