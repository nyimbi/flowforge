import { describe, expect, it } from "vitest";

import { sampleWorkflow } from "../src/fixtures.js";
import { parseScenarios, runScenarios } from "../src/scenarios.js";

describe("parseScenarios", () => {
	it("reads name, events, and expectation, and skips comments and blank lines", () => {
		const { scenarios, errors } = parseScenarios("# header\n\nhappy | begin_review approve | terminated\n");
		expect(errors).toEqual([]);
		expect(scenarios).toEqual([{ name: "happy", events: ["begin_review", "approve"], expected: "terminated" }]);
	});

	it("reports malformed lines with their line number", () => {
		const { scenarios, errors } = parseScenarios("ok | a | b\nbroken line\n | a | b");
		expect(scenarios).toHaveLength(1);
		expect(errors).toEqual(['line 2: expected "name | events | expected"', 'line 3: expected "name | events | expected"']);
	});
});

describe("runScenarios", () => {
	it("passes when the run ends in the expected state and fails otherwise", () => {
		const wf = sampleWorkflow();
		const outcomes = runScenarios(wf, [
			{ name: "one step", events: ["begin_review"], expected: "in_review" },
			{ name: "wrong expectation", events: ["begin_review"], expected: "draft" },
		]);
		expect(outcomes.map((o) => o.passed)).toEqual([true, false]);
		expect(outcomes[1].actual).toBe("in_review");
	});
});
