import { describe, expect, it } from "vitest";

import { resolvePolicy, simulate } from "../src/simulation.js";
import type { WorkflowDef } from "../src/types.js";

const wf = (overrides: Partial<WorkflowDef>): WorkflowDef => ({
	id: "w",
	name: "w",
	version: 1,
	states: [
		{ id: "a", name: "a", kind: "manual_review" },
		{ id: "b", name: "b", kind: "terminal_success" },
	],
	transitions: [
		{
			id: "go",
			from: "a",
			to: "b",
			event: "go",
			effects: [{ kind: "notify", retry: { max_attempts: 5 } }, { kind: "set" }],
		},
	],
	initial_state: "a",
	terminal_states: ["b"],
	...overrides,
});

describe("resolvePolicy", () => {
	it("matches the shared worked examples", () => {
		expect(resolvePolicy(undefined, undefined)).toBeNull();
		expect(resolvePolicy({ max_attempts: 2, backoff_seconds: 7 }, undefined)).toEqual({ max_attempts: 2, backoff_seconds: 7 });
		expect(resolvePolicy({ max_attempts: 2, backoff_seconds: 7, timeout_seconds: 9 }, { max_attempts: 5 })).toEqual({
			max_attempts: 5,
			backoff_seconds: 7,
			timeout_seconds: 9,
		});
	});
});

describe("simulate reports execution policy per envelope effect", () => {
	it("lists notify with its resolved policy and omits effects that write no envelope", () => {
		const result = simulate(wf({ execution: { max_attempts: 2, backoff_seconds: 30 } }), { events: ["go"] });
		expect(result.trace[0].policies).toEqual([
			{ kind: "notify", execution: { max_attempts: 5, backoff_seconds: 30 } },
		]);
	});

	it("uses the effect retry alone when the workflow has no policy", () => {
		const result = simulate(wf({}), { events: ["go"] });
		expect(result.trace[0].policies).toEqual([{ kind: "notify", execution: { max_attempts: 5 } }]);
	});
});
