import { describe, it, expect } from "vitest";
import { parseOutputSchema, placeholderNames, validateEffect, type AiCallEffect } from "../../src/modeller/aiCallEditor";

const base: AiCallEffect = {
  model: "claude-sonnet-5-5", prompt_template: "Summarise {{claim}}", inputs: { claim: "context.id" },
  output_schema: '{"type":"object"}', max_cost_usd: 1, timeout_seconds: 60, retries: 0, review: false,
};

describe("aiCallEditor", () => {
  it("parses schema", () => {
    expect(parseOutputSchema('{"type":"object"}').ok).toBe(true);
    expect(parseOutputSchema("not json").ok).toBe(false);
  });
  it("finds placeholders", () => {
    expect(placeholderNames("a {{x}} b {{y}}")).toEqual(["x", "y"]);
  });
  it("validates effect", () => {
    expect(validateEffect(base, ["claude-sonnet-5-5"])).toEqual([]);
    expect(validateEffect({ ...base, model: "other" }, ["claude-sonnet-5-5"])).toContain("model_not_allowed");
    expect(validateEffect({ ...base, inputs: {} }, ["claude-sonnet-5-5"])).toContain("missing_input:claim");
  });
});
