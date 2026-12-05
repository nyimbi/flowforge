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

const fixtures: Record<string, () => WorkflowDef> = { loop: reviewLoop, wide: wideBranch };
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
