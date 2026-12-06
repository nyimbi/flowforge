/** M7 U7-8: the React ai_call effect editor mirrors Python's U7-1 messages. */

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AiEffectEditor } from "../src/modeller/AiEffectEditor";
import type { AiCallEffect } from "../src/modeller/aiCallEditor";

const base: AiCallEffect = {
  model: "claude-sonnet-5-5",
  prompt_template: "Summarise {{claim_id}}",
  inputs: { claim_id: "context.id" },
  output_schema: '{"type":"object"}',
  max_tokens: 1024,
  max_cost_usd: 1,
  timeout_seconds: 60,
  retries: 2,
  review: false,
};

const renderEditor = (effect: AiCallEffect = base, onChange = vi.fn()) => {
  render(<AiEffectEditor effect={effect} allowList={["claude-sonnet-5-5", "gpt-5"]} onChange={onChange} />);
  return onChange;
};

describe("aiEffectEditor (U7-8)", () => {
  it("offers the allow-list models and reports a valid effect", () => {
    renderEditor();
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
      "claude-sonnet-5-5", "gpt-5",
    ]);
    expect(screen.getByText("valid")).toBeTruthy();
    expect(screen.getByLabelText("placeholders").textContent).toBe("claim_id");
  });

  it("shows the same messages as the Python validator for each U7-1 case", () => {
    renderEditor({ ...base, prompt_template: "hello {{x}}" });
    expect(screen.getByText("placeholder {{x}} has no input")).toBeTruthy();

    renderEditor({ ...base, inputs: { claim_id: "bad" } });
    expect(screen.getByText("invalid input path: bad")).toBeTruthy();

    renderEditor({ ...base, output_schema: '{"type":123}' });
    expect(screen.getByText("output_schema is not valid JSON Schema")).toBeTruthy();
  });

  it("emits changes for model, inputs, cost cap and review toggle", () => {
    const onChange = renderEditor();
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "gpt-5" } });
    expect(onChange.mock.calls[0][0].model).toBe("gpt-5");

    fireEvent.change(screen.getByLabelText("Context path"), { target: { value: "context.claim.id" } });
    expect(onChange.mock.calls[1][0].inputs).toEqual({ claim_id: "context.claim.id" });

    fireEvent.change(screen.getByLabelText("Cost cap (USD)"), { target: { value: "0.25" } });
    expect(onChange.mock.calls[2][0].max_cost_usd).toBe(0.25);

    fireEvent.click(screen.getByLabelText("Require human review"));
    expect(onChange.mock.calls[3][0].review).toBe(true);
  });
});
