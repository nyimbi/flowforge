/** ai_call effect editor view models (M7 U7-8).
 *
 * Validation messages mirror the Python ``AiCallSpec`` in
 * ``flowforge.dsl.workflow_def`` (U7-1) byte-for-byte.
 */

export interface AiCallEffect {
	model: string;
	prompt_template: string;
	inputs: Record<string, string>;
	output_schema: string;
	max_tokens?: number;
	max_cost_usd: number;
	timeout_seconds: number;
	retries: number;
	review: boolean;
}

const INPUT_PATH = /^context(\.[A-Za-z_][A-Za-z0-9_]*)+$/;
const PLACEHOLDER = /\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}/g;

export function parseOutputSchema(text: string): { ok: boolean; error?: string } {
	let parsed: unknown;
	try {
		parsed = JSON.parse(text);
	} catch (exc) {
		return { ok: false, error: String(exc) };
	}
	if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
		return { ok: false, error: "schema must be an object" };
	}
	const schema = parsed as Record<string, unknown>;
	if (schema.type !== undefined) {
		const types = Array.isArray(schema.type) ? schema.type : [schema.type];
		const valid = new Set([
			"null", "boolean", "object", "array", "number", "string", "integer",
		]);
		if (types.some((value) => typeof value !== "string" || !valid.has(value))) {
			return { ok: false, error: "invalid type" };
		}
	}
	if (schema.properties !== undefined && (
		schema.properties === null || typeof schema.properties !== "object" || Array.isArray(schema.properties)
	)) {
		return { ok: false, error: "invalid properties" };
	}
	return { ok: true };
}

export function placeholderNames(template: string): string[] {
	return [...template.matchAll(PLACEHOLDER)].map((match) => match[1]);
}

export function validateEffect(effect: AiCallEffect, allowList: string[]): string[] {
	const errors: string[] = [];
	if (!allowList.includes(effect.model)) errors.push("model_not_allowed");
	for (const name of placeholderNames(effect.prompt_template)) {
		if (!(name in effect.inputs)) errors.push(`placeholder {{${name}}} has no input`);
	}
	for (const [name, path] of Object.entries(effect.inputs)) {
		if (!INPUT_PATH.test(path ?? "")) errors.push(`invalid input path: ${path}`);
		void name;
	}
	if (!parseOutputSchema(effect.output_schema).ok) {
		errors.push("output_schema is not valid JSON Schema");
	}
	const maxTokens = effect.max_tokens ?? 1024;
	if (maxTokens < 1 || maxTokens > 8192) errors.push("max_tokens must be between 1 and 8192");
	if (effect.max_cost_usd <= 0 || effect.max_cost_usd > 50) {
		errors.push("max_cost_usd must be greater than 0 and at most 50");
	}
	if (effect.timeout_seconds < 1 || effect.timeout_seconds > 300) {
		errors.push("timeout_seconds must be between 1 and 300");
	}
	if (effect.retries < 0 || effect.retries > 3) errors.push("retries must be between 0 and 3");
	return errors;
}
