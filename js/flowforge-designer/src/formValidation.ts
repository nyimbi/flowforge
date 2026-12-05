import type { FormSpec, ValidationIssue } from "./types.js";

const FIELD_ID = /^[a-z][a-z0-9_]*$/;

/**
 * Guardrails for a form spec, run before the form is saved or used by a
 * workflow. Errors block use; warnings flag likely mistakes that are still valid.
 */
export const validateForm = (form: FormSpec): ValidationIssue[] => {
	const issues: ValidationIssue[] = [];
	const seen = new Set<string>();
	const ids = new Set(form.fields.map((f) => f.id));

	form.fields.forEach((field, index) => {
		const path = `fields/${field.id || index}`;
		const push = (severity: ValidationIssue["severity"], code: string, message: string): void =>
			void issues.push({ severity, code, message, path });

		if (!FIELD_ID.test(field.id)) {
			push("error", "FORM_BAD_FIELD_ID", `Field id "${field.id}" must be lower snake_case, starting with a letter.`);
		}
		if (seen.has(field.id)) {
			push("error", "FORM_DUPLICATE_FIELD", `Field id "${field.id}" is used more than once.`);
		}
		seen.add(field.id);

		if (!field.label.trim()) {
			push("warning", "FORM_NO_LABEL", `Field "${field.id}" has no label, so users see only its id.`);
		}
		if (field.kind === "enum" && (field.options ?? []).length === 0) {
			push("error", "FORM_NO_OPTIONS", `Enum field "${field.id}" has no options.`);
		}
		if (field.min !== undefined && field.max !== undefined && field.min > field.max) {
			push("error", "FORM_RANGE", `Field "${field.id}" has min ${field.min} greater than max ${field.max}.`);
		}
		if (field.pattern !== undefined) {
			try {
				new RegExp(field.pattern);
			} catch {
				push("error", "FORM_BAD_PATTERN", `Field "${field.id}" has a pattern that is not a valid regular expression.`);
			}
		}
		for (const rule of field.rules ?? []) {
			if (!ids.has(rule.when_field)) {
				push("error", "FORM_UNKNOWN_RULE_FIELD", `Field "${field.id}" has a rule on "${rule.when_field}", which is not a field in this form.`);
			}
		}
		if (field.pii && !field.required) {
			push("warning", "FORM_PII_OPTIONAL", `PII field "${field.id}" is optional. Confirm that is intended.`);
		}
	});

	return issues;
};
