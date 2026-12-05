import { simulate } from "./simulation.js";
import type { WorkflowDef } from "./types.js";

/**
 * A scenario is one line: `name | event event ... | expected`. The expected
 * field is a state id, or `terminated` to require that the run reached a
 * terminal state. Blank lines and lines starting with `#` are skipped.
 */
export interface Scenario {
	name: string;
	events: string[];
	expected: string;
}

export interface ScenarioOutcome extends Scenario {
	passed: boolean;
	actual: string | null;
	error?: string;
}

export const parseScenarios = (text: string): { scenarios: Scenario[]; errors: string[] } => {
	const scenarios: Scenario[] = [];
	const errors: string[] = [];
	text.split("\n").forEach((raw, index) => {
		const line = raw.trim();
		if (!line || line.startsWith("#")) return;
		const parts = line.split("|").map((p) => p.trim());
		if (parts.length !== 3 || !parts[0] || !parts[2]) {
			errors.push(`line ${index + 1}: expected "name | events | expected"`);
			return;
		}
		scenarios.push({
			name: parts[0],
			events: parts[1].split(/\s+/).filter(Boolean),
			expected: parts[2],
		});
	});
	return { scenarios, errors };
};

export const runScenarios = (wf: WorkflowDef, scenarios: Scenario[]): ScenarioOutcome[] =>
	scenarios.map((scenario) => {
		const result = simulate(wf, { events: scenario.events });
		const actual = result.terminated ? "terminated" : result.final_state ?? null;
		const reached = scenario.expected === "terminated" ? result.terminated : result.final_state === scenario.expected;
		return {
			...scenario,
			actual,
			passed: reached,
		};
	});
