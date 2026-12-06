/** ai_call effect editor view models (M7 U7-8). */

export interface AiCallEffect {
  model: string;
  prompt_template: string;
  inputs: Record<string, string>;
  output_schema: string;
  max_cost_usd: number;
  timeout_seconds: number;
  retries: number;
  review: boolean;
}

export function parseOutputSchema(text: string): { ok: boolean; error?: string } {
  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object") return { ok: false, error: "schema must be an object" };
    return { ok: true };
  } catch (exc) {
    return { ok: false, error: String(exc) };
  }
}

export function placeholderNames(template: string): string[] {
  return [...template.matchAll(/\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}/g)].map((m) => m[1]);
}

export function validateEffect(effect: AiCallEffect, allowList: string[]): string[] {
  const errors: string[] = [];
  if (!allowList.includes(effect.model)) errors.push("model_not_allowed");
  if (!effect.prompt_template) errors.push("missing_prompt");
  if (!parseOutputSchema(effect.output_schema).ok) errors.push("invalid_schema");
  for (const name of placeholderNames(effect.prompt_template)) {
    if (!(name in effect.inputs)) errors.push(`missing_input:${name}`);
  }
  return errors;
}
