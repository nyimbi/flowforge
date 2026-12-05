import { describe, expect, it } from "vitest";

import { sampleWorkflow } from "../src/fixtures.js";
import { classifyChange, diffWorkflows, revertEntry, versionAdvice } from "../src/diff.js";
import type { WorkflowDef } from "../src/types.js";

const edit = (fn: (wf: WorkflowDef) => WorkflowDef): [WorkflowDef, WorkflowDef] => {
	const before = sampleWorkflow();
	return [before, fn(structuredClone(before))];
};

describe("classifyChange", () => {
	it("treats removals and routing changes as breaking", () => {
		const [b1, a1] = edit((wf) => ({ ...wf, transitions: wf.transitions.slice(1) }));
		expect(diffWorkflows(b1, a1).every((e) => classifyChange(e) === "breaking")).toBe(true);

		const [b2, a2] = edit((wf) => {
			wf.transitions[0].to = wf.states[0].id;
			return wf;
		});
		const routing = diffWorkflows(b2, a2).find((e) => e.path === `transitions/${a2.transitions[0].id}`);
		expect(routing && classifyChange(routing)).toBe("breaking");
	});

	it("treats additions as additive and renames as cosmetic", () => {
		const [b, a] = edit((wf) => {
			wf.states.push({ id: "extra", name: "Extra", kind: "manual_review" });
			return wf;
		});
		const added = diffWorkflows(b, a).find((e) => e.kind === "added");
		expect(added && classifyChange(added)).toBe("additive");

		const [b2, a2] = edit((wf) => {
			wf.states[0].name = "Renamed";
			return wf;
		});
		expect(diffWorkflows(b2, a2).map(classifyChange)).toEqual(["cosmetic"]);
	});

	it("treats a changed state kind as breaking", () => {
		const [b, a] = edit((wf) => {
			wf.states[0].kind = "terminal_fail";
			return wf;
		});
		expect(diffWorkflows(b, a).map(classifyChange)).toEqual(["breaking"]);
	});
});

describe("revertEntry", () => {
	it("restores the baseline for a modified state and removes an added one", () => {
		const [before, after] = edit((wf) => {
			wf.states[0].name = "Renamed";
			wf.states.push({ id: "extra", name: "Extra", kind: "manual_review" });
			return wf;
		});
		const entries = diffWorkflows(before, after);
		let working = after;
		for (const e of entries) working = revertEntry(working, e);
		expect(working.states).toEqual(before.states);
	});

	it("restores a removed transition and the initial state", () => {
		const [before, after] = edit((wf) => ({ ...wf, initial_state: "nope", transitions: wf.transitions.slice(1) }));
		let working = after;
		for (const e of diffWorkflows(before, after)) working = revertEntry(working, e);
		expect(working.initial_state).toBe(before.initial_state);
		expect(working.transitions).toHaveLength(before.transitions.length);
	});
});

describe("versionAdvice", () => {
	it("is silent when nothing changed or the version was bumped", () => {
		const before = sampleWorkflow();
		expect(versionAdvice(before, structuredClone(before)).message).toBeNull();
		const bumped = structuredClone(before);
		bumped.transitions = bumped.transitions.slice(1);
		bumped.version = before.version + 1;
		expect(versionAdvice(before, bumped).message).toBeNull();
	});

	it("warns strongly about breaking changes and mildly about cosmetic ones", () => {
		const before = sampleWorkflow();
		const breakingEdit = structuredClone(before);
		breakingEdit.transitions = breakingEdit.transitions.slice(1);
		expect(versionAdvice(before, breakingEdit).message).toContain("breaking change");

		const cosmetic = structuredClone(before);
		cosmetic.states[0].name = "Renamed";
		const advice = versionAdvice(before, cosmetic);
		expect(advice.breaking).toBe(0);
		expect(advice.message).toContain("Bump the version");
	});
});
