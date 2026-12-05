import { createRoot } from "react-dom/client";

import { Designer } from "../src/Designer.js";
import { sampleForm, sampleWorkflow } from "../src/fixtures.js";
import { createDesignerStore } from "../src/store.js";
import type { WorkflowDef } from "../src/types.js";

// Fixture with a reject loop, so back-edge routing can be inspected.
const reviewLoop = (): WorkflowDef => ({
	id: "review_loop",
	name: "Review loop",
	version: 1,
	initial_state: "draft",
	terminal_states: ["approved"],
	states: [
		{ id: "draft", name: "Draft", kind: "manual_review" },
		{ id: "review", name: "Review", kind: "manual_review" },
		{ id: "approved", name: "Approved", kind: "terminal_success" },
	],
	transitions: [
		{ id: "t1", from: "draft", to: "review", event: "submit" },
		{ id: "t2", from: "review", to: "approved", event: "approve" },
		{ id: "t3", from: "review", to: "draft", event: "reject" },
	],
} as unknown as WorkflowDef);

const params = new URLSearchParams(window.location.search);
// Wide branch: one state fans out to three, and one leads back to the start.
const wideBranch = (): WorkflowDef => ({
	id: "wide",
	name: "Wide branch",
	version: 1,
	initial_state: "intake",
	terminal_states: ["closed"],
	states: [
		{ id: "intake", name: "Intake", kind: "automatic" },
		{ id: "triage", name: "Triage", kind: "manual_review" },
		{ id: "fast", name: "Fast track", kind: "automatic" },
		{ id: "standard", name: "Standard", kind: "manual_review" },
		{ id: "escalate", name: "Escalate", kind: "subworkflow" },
		{ id: "closed", name: "Closed", kind: "terminal_success" },
	],
	transitions: [
		{ id: "a", from: "intake", to: "triage", event: "received" },
		{ id: "b", from: "triage", to: "fast", event: "simple" },
		{ id: "c", from: "triage", to: "standard", event: "normal" },
		{ id: "d", from: "triage", to: "escalate", event: "complex" },
		{ id: "e", from: "fast", to: "closed", event: "done" },
		{ id: "f", from: "standard", to: "closed", event: "done" },
		{ id: "g", from: "escalate", to: "triage", event: "returned" },
	],
} as unknown as WorkflowDef);

// Deep chain with a skip and two loops: stresses depth, skip edges, and several back-edges.
const deepLoops = (): WorkflowDef => {
	const names = ["Draft", "Check", "Assess", "Verify", "Approve", "Notify", "Archive", "Done"];
	const ids = names.map((n) => n.toLowerCase());
	const states = ids.map((id, i) => ({
		id,
		name: names[i],
		kind: i === ids.length - 1 ? "terminal_success" : "manual_review",
	}));
	const transitions = [
		{ id: "f1", from: "draft", to: "check", event: "submit" },
		{ id: "f2", from: "check", to: "assess", event: "pass" },
		{ id: "f3", from: "assess", to: "verify", event: "pass" },
		{ id: "f4", from: "verify", to: "approve", event: "pass" },
		{ id: "f5", from: "approve", to: "notify", event: "sign" },
		{ id: "f6", from: "notify", to: "archive", event: "sent" },
		{ id: "f7", from: "archive", to: "done", event: "close" },
		{ id: "skip", from: "check", to: "approve", event: "fast_track" },
		{ id: "b1", from: "check", to: "draft", event: "fix" },
		{ id: "b2", from: "verify", to: "assess", event: "rework" },
		{ id: "b3", from: "approve", to: "draft", event: "reject" },
	];
	return { id: "deep", name: "Deep loops", version: 1, initial_state: "draft", terminal_states: ["done"], states, transitions } as unknown as WorkflowDef;
};

// Two loops back to the start from overlapping heights, on the same side.
const stackedLoops = (): WorkflowDef => ({
	id: "stacked",
	name: "Stacked loops",
	version: 1,
	initial_state: "draft",
	terminal_states: ["done"],
	states: [
		{ id: "draft", name: "Draft", kind: "manual_review" },
		{ id: "review", name: "Review", kind: "manual_review" },
		{ id: "fix", name: "Fix", kind: "manual_review" },
		{ id: "done", name: "Done", kind: "terminal_success" },
	],
	transitions: [
		{ id: "s1", from: "draft", to: "review", event: "submit" },
		{ id: "s2", from: "review", to: "fix", event: "needs_work" },
		{ id: "s3", from: "fix", to: "review", event: "resubmit" },
		{ id: "s4", from: "review", to: "draft", event: "reject" },
		{ id: "s5", from: "fix", to: "draft", event: "abandon" },
		{ id: "s6", from: "review", to: "done", event: "approve" },
	],
} as unknown as WorkflowDef);

const fixtures: Record<string, () => WorkflowDef> = { loop: reviewLoop, wide: wideBranch, deep: deepLoops, stacked: stackedLoops };
const workflow = fixtures[params.get("fixture") ?? ""]?.() ?? sampleWorkflow();
const store = createDesignerStore({ workflow, form: sampleForm() });
const summary = params.get("overview") === "1"
	? {
			scope: "workflow" as const,
			activeInstances: 5,
			failedFires: 2,
			pendingTimers: 1,
			instancesByState: { submitted: 1, in_review: 3, retired_state: 1 },
			asOf: "2026-12-05T10:00:00Z",
		}
	: undefined;
createRoot(document.getElementById("root") as HTMLElement).render(
	<Designer store={store} runtimeSummary={summary} permissions={params.get("role") === "viewer" ? { edit: false, simulate: true, manageVersions: false } : undefined} />,
);
