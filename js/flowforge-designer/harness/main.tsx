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
const workflow = params.get("fixture") === "loop" ? reviewLoop() : sampleWorkflow();
const store = createDesignerStore({ workflow, form: sampleForm() });
createRoot(document.getElementById("root") as HTMLElement).render(<Designer store={store} />);
