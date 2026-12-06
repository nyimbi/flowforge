/** M0 A-02: adapter idempotence over every committed workflow fixture. */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { fromEngine, toEngine } from "../src/dslAdapter";
import { sampleForm, sampleWorkflow } from "../src/fixtures";

// Recorded explicitly so the test never globs the examples directory at run time.
const WORKFLOW_FIXTURES = [
  "examples/building-permit/generated/workflows/field_inspection/definition.json",
  "examples/building-permit/generated/workflows/permit_decision/definition.json",
  "examples/building-permit/generated/workflows/permit_intake/definition.json",
  "examples/building-permit/generated/workflows/permit_issuance/definition.json",
  "examples/building-permit/generated/workflows/plan_review/definition.json",
  "examples/hiring-pipeline/generated/workflows/complete_hire/definition.json",
  "examples/hiring-pipeline/generated/workflows/conduct_interview/definition.json",
  "examples/hiring-pipeline/generated/workflows/extend_offer/definition.json",
  "examples/hiring-pipeline/generated/workflows/screen_candidate/definition.json",
  "examples/hiring-pipeline/generated/workflows/source_candidate/definition.json",
];

const canonical = (value: unknown): string => JSON.stringify(value, Object.keys(value as object).sort());

describe("dsl_adapter_idempotent over fixtures", () => {
  it("covers every recorded workflow definition fixture", () => {
    expect(WORKFLOW_FIXTURES.length).toBe(10);
    for (const fixture of WORKFLOW_FIXTURES) {
      const engine = JSON.parse(
        readFileSync(resolve(process.cwd(), "../../", fixture), "utf8"),
      );
      const once = toEngine(fromEngine(engine));
      const twice = toEngine(fromEngine(once));
      expect(canonical(twice), fixture).toBe(canonical(once));
    }
  });

  it("covers every designer sample", () => {
    for (const sample of [sampleWorkflow(), sampleForm()]) {
      if (!("states" in sample)) continue;
      const engine = toEngine(sample as never);
      const once = toEngine(fromEngine(engine));
      const twice = toEngine(fromEngine(once));
      expect(canonical(twice)).toBe(canonical(once));
    }
  });
});
