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
    expect(parseOutputSchema('{"type":123}').ok).toBe(false);
    expect(parseOutputSchema('{"properties":[]}').ok).toBe(false);
  });
  it("finds placeholders", () => {
    expect(placeholderNames("a {{x}} b {{y}}")).toEqual(["x", "y"]);
  });
  it("validates effect with Python's messages", () => {
    expect(validateEffect(base, ["claude-sonnet-5-5"])).toEqual([]);
    expect(validateEffect({ ...base, model: "other" }, ["claude-sonnet-5-5"])).toContain("model_not_allowed");
    expect(validateEffect({ ...base, inputs: {} }, ["claude-sonnet-5-5"])).toContain("placeholder {{claim}} has no input");
    expect(validateEffect({ ...base, inputs: { claim: "bad" } }, ["claude-sonnet-5-5"])).toContain("invalid input path: bad");
    expect(validateEffect({ ...base, output_schema: '{"type":123}' }, ["claude-sonnet-5-5"])).toContain("output_schema is not valid JSON Schema");
    expect(validateEffect({ ...base, max_cost_usd: 0 }, ["claude-sonnet-5-5"])).toContain("max_cost_usd must be greater than 0 and at most 50");
    expect(validateEffect({ ...base, timeout_seconds: 0 }, ["claude-sonnet-5-5"])).toContain("timeout_seconds must be between 1 and 300");
    expect(validateEffect({ ...base, retries: 4 }, ["claude-sonnet-5-5"])).toContain("retries must be between 0 and 3");
    expect(validateEffect({ ...base, max_tokens: 0 }, ["claude-sonnet-5-5"])).toContain("max_tokens must be between 1 and 8192");
  });
});
