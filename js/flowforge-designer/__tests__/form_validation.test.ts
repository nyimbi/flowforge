import { describe, expect, it } from "vitest";

import { sampleForm } from "../src/fixtures.js";
import { validateForm } from "../src/formValidation.js";
import type { FormSpec } from "../src/types.js";

const codes = (form: FormSpec): string[] => validateForm(form).map((i) => i.code);

describe("validateForm", () => {
	it("passes the sample form with no errors", () => {
		expect(validateForm(sampleForm()).filter((i) => i.severity === "error")).toEqual([]);
	});

	it("flags duplicate, malformed, and unknown-rule field ids", () => {
		const form = sampleForm();
		form.fields.push({ ...form.fields[0] });
		form.fields.push({ id: "Bad-Id", label: "x", kind: "text" });
		form.fields[0].rules = [{ when_field: "ghost", op: "eq", value: 1, action: "show" }];
		expect(codes(form)).toEqual(expect.arrayContaining(["FORM_DUPLICATE_FIELD", "FORM_BAD_FIELD_ID", "FORM_UNKNOWN_RULE_FIELD"]));
	});

	it("flags enums without options, inverted ranges, and invalid patterns", () => {
		const form: FormSpec = {
			id: "f",
			name: "f",
			version: 1,
			fields: [
				{ id: "choice", label: "Choice", kind: "enum", options: [] },
				{ id: "amount", label: "Amount", kind: "number", min: 10, max: 2 },
				{ id: "code", label: "Code", kind: "text", pattern: "([" },
			],
		};
		expect(codes(form)).toEqual(["FORM_NO_OPTIONS", "FORM_RANGE", "FORM_BAD_PATTERN"]);
	});

	it("warns on missing labels and optional PII without treating them as errors", () => {
		const form: FormSpec = {
			id: "f",
			name: "f",
			version: 1,
			fields: [{ id: "email_addr", label: " ", kind: "email", pii: true }],
		};
		const issues = validateForm(form);
		expect(issues.map((i) => [i.code, i.severity])).toEqual([
			["FORM_NO_LABEL", "warning"],
			["FORM_PII_OPTIONAL", "warning"],
		]);
	});
});
