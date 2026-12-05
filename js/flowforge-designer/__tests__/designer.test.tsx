import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CSSProperties } from "react";

import { Designer, type DesignerNodePaletteItem } from "../src/Designer.js";
import { DiffViewer } from "../src/DiffViewer.js";
import { diffWorkflows } from "../src/diff.js";
import { sampleForm, sampleWorkflow } from "../src/fixtures.js";
import { simulate } from "../src/simulation.js";
import { createDesignerStore, type NodePaletteItem } from "../src/store.js";
import type { WorkflowDef } from "../src/types.js";
import { validateWorkflow } from "../src/validation.js";

describe("createDesignerStore", () => {
	it("exposes the seeded workflow", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		expect(store.getState().workflow.states).toHaveLength(3);
		expect(store.getState().workflow.transitions).toHaveLength(3);
	});

	it("supports undo/redo on state edits via temporal middleware", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		store.getState().updateState("in_review", { name: "Reviewing" });
		expect(store.getState().workflow.states[1]?.name).toBe("Reviewing");

		act(() => {
			store.temporal.getState().undo();
		});
		expect(store.getState().workflow.states[1]?.name).toBe("In review");

		act(() => {
			store.temporal.getState().redo();
		});
		expect(store.getState().workflow.states[1]?.name).toBe("Reviewing");
	});

	it("removes transitions when their endpoints disappear", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		store.getState().removeState("in_review");
		const wf = store.getState().workflow;
		expect(wf.states.find((s) => s.id === "in_review")).toBeUndefined();
		// All transitions touching in_review should be gone.
		expect(wf.transitions.every((t) => t.from !== "in_review" && t.to !== "in_review")).toBe(
			true,
		);
	});

	it("adds palette nodes with serialized canvas positions", () => {
		const store = createDesignerStore();
		store.getState().addNode({
			type: "task",
			position: { x: 240, y: 180 },
		});

		const state = store.getState().workflow.states[0];
		expect(state?.kind).toBe("automatic");
		const workflow = store.getState().workflow as WorkflowDef & {
			metadata?: {
				nodes?: Record<string, { position: { x: number; y: number } }>;
			};
		};
		expect(workflow.metadata?.nodes?.[state?.id ?? ""]?.position).toEqual({
			x: 240,
			y: 180,
		});
	});

	it("supports host-defined palette items in the store", () => {
		const nodePalette: NodePaletteItem[] = [
			{
				type: "review-timer",
				label: "Review timer node",
				title: "Review timer",
				stateKind: "timer",
				idPrefix: "review_timer",
				stateName: "Review timer",
			},
		];
		const store = createDesignerStore({
			nodePalette,
			includeDefaultNodePalette: false,
		});

		store.getState().addNode({
			type: "review-timer",
			position: { x: 320, y: 220 },
		});
		store.getState().addNode({
			type: "state",
			position: { x: 120, y: 80 },
		});

		const states = store.getState().workflow.states;
		expect(states).toHaveLength(1);
		expect(states[0]).toMatchObject({
			id: "review_timer_1",
			name: "Review timer 1",
			kind: "timer",
		});
	});

	it("reorders form fields with moveField", () => {
		const store = createDesignerStore({ form: sampleForm() });
		store.getState().moveField("notes", 0);
		expect(store.getState().form?.fields[0]?.id).toBe("notes");
	});
});

describe("validateWorkflow", () => {
	it("returns no errors for the sample workflow", () => {
		const issues = validateWorkflow(sampleWorkflow());
		expect(issues.filter((i) => i.severity === "error")).toEqual([]);
	});

	it("flags unknown initial_state", () => {
		const wf = sampleWorkflow();
		wf.initial_state = "ghost";
		const issues = validateWorkflow(wf);
		expect(issues.find((i) => i.code === "WF_INITIAL_UNKNOWN")).toBeDefined();
	});

	it("flags transitions to unknown states", () => {
		const wf = sampleWorkflow();
		wf.transitions.push({ id: "tx", from: "submitted", to: "missing", event: "ev" });
		const issues = validateWorkflow(wf);
		expect(issues.find((i) => i.code === "TRANS_TO_UNKNOWN")).toBeDefined();
	});

	it("flags duplicate state ids", () => {
		const wf = sampleWorkflow();
		wf.states.push({ id: "submitted", name: "dup", kind: "automatic" });
		const issues = validateWorkflow(wf);
		expect(issues.find((i) => i.code === "STATE_DUP")).toBeDefined();
	});
});

describe("simulate", () => {
	it("walks happy path to terminal", () => {
		const result = simulate(sampleWorkflow(), {
			events: ["begin_review", "approve"],
		});
		expect(result.terminated).toBe(true);
		expect(result.final_state).toBe("closed");
		expect(result.trace).toHaveLength(2);
	});

	it("stops when no transition matches the event", () => {
		const result = simulate(sampleWorkflow(), { events: ["unknown_event"] });
		expect(result.trace).toEqual([]);
		expect(result.terminated).toBe(false);
		expect(result.final_state).toBe("submitted");
	});
});

describe("diffWorkflows", () => {
	it("detects added, removed, and modified entities", () => {
		const before = sampleWorkflow();
		const after: WorkflowDef = {
			...sampleWorkflow(),
			name: "Claim intake v2",
			states: [
				...sampleWorkflow().states.filter((s) => s.id !== "in_review"),
				{ id: "in_review", name: "Reviewing now", kind: "manual_review" },
				{ id: "rejected", name: "Rejected", kind: "terminal_fail" },
			],
			transitions: [
				...sampleWorkflow().transitions.filter((t) => t.id !== "t3"),
				{ id: "t4", from: "in_review", to: "rejected", event: "reject" },
			],
			terminal_states: ["closed", "rejected"],
		};

		const entries = diffWorkflows(before, after);
		const kinds = entries.map((e) => `${e.kind}:${e.path}`);
		expect(kinds).toContain("modified:name");
		expect(kinds).toContain("modified:states/in_review");
		expect(kinds).toContain("added:states/rejected");
		expect(kinds).toContain("added:transitions/t4");
		expect(kinds).toContain("removed:transitions/t3");
	});
});

describe("Designer (integration)", () => {
	it("renders the canvas and selects a state on click + commit", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);

		const stateNode = screen.getByTestId("canvas-state-in_review");
		fireEvent.click(stateNode);

		const panel = screen.getByTestId("property-panel");
		expect(within(panel).getByText(/State: in_review/)).toBeInTheDocument();

		// Edit name + commit, store should reflect the new value.
		const nameInput = screen.getByTestId("state-name-input") as HTMLInputElement;
		fireEvent.change(nameInput, { target: { value: "Under review" } });
		fireEvent.click(screen.getByTestId("state-name-commit"));

		expect(store.getState().workflow.states.find((s) => s.id === "in_review")?.name).toBe(
			"Under review",
		);
	});

	it("switches to the form builder tab and adds a field via the palette", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow(), form: sampleForm() });
		render(<Designer store={store} withReactFlow={false} />);

		fireEvent.click(screen.getByTestId("tab-form"));
		expect(screen.getByTestId("form-builder")).toBeInTheDocument();

		fireEvent.click(screen.getByTestId("palette-date"));
		const fields = store.getState().form?.fields ?? [];
		expect(fields.some((f) => f.kind === "date")).toBe(true);
	});

	it("shows an empty canvas state and adds the first state", () => {
		const store = createDesignerStore();
		render(<Designer store={store} withReactFlow={false} />);

		expect(screen.getByTestId("canvas-empty-state")).toHaveTextContent("Add your first state");
		fireEvent.click(screen.getByTestId("canvas-empty-add-state"));

		expect(store.getState().workflow.states).toHaveLength(1);
		expect(screen.getByTestId("canvas-state-state_node_1")).toBeInTheDocument();
	});

	it("adds a dragged palette node to the canvas", () => {
		const store = createDesignerStore();
		render(<Designer store={store} withReactFlow={false} />);

		const data = new Map<string, string>();
		const dataTransfer = {
			dropEffect: "move",
			effectAllowed: "all",
			setData: (format: string, value: string): void => {
				data.set(format, value);
			},
			getData: (format: string): string => data.get(format) ?? "",
		};

		fireEvent.dragStart(screen.getByTestId("palette-node-gate"), { dataTransfer });
		fireEvent.drop(screen.getByTestId("ff-canvas"), {
			clientX: 220,
			clientY: 140,
			dataTransfer,
		});

		expect(store.getState().workflow.states[0]?.kind).toBe("parallel_fork");
		expect(screen.getByTestId("canvas-state-gate_node_1")).toBeInTheDocument();
	});

	it("renders host-provided node palette items", () => {
		const store = createDesignerStore();
		const nodePalette: DesignerNodePaletteItem[] = [
			{
				type: "domain-approval",
				label: "Domain approval node",
				title: "Domain approval",
				stateKind: "manual_review",
				idPrefix: "domain_approval",
				stateName: "Domain approval",
			},
		];
		render(
			<Designer
				store={store}
				withReactFlow={false}
				nodePalette={nodePalette}
				includeDefaultNodePalette={false}
			/>,
		);

		expect(screen.queryByTestId("palette-node-state")).not.toBeInTheDocument();
		fireEvent.click(screen.getByTestId("palette-node-domain-approval"));

		expect(store.getState().workflow.states[0]).toMatchObject({
			id: "domain_approval_1",
			name: "Domain approval 1",
			kind: "manual_review",
		});
		expect(screen.getByTestId("canvas-state-domain_approval_1")).toBeInTheDocument();
	});

	it("adds a conditional rule to a field via the rules editor", () => {
		const store = createDesignerStore({ form: sampleForm() });
		render(<Designer store={store} withReactFlow={false} initialTab="form" />);

		// Pick the first field (claim_id).
		fireEvent.click(screen.getByTestId("form-field-claim_id"));
		fireEvent.click(screen.getByTestId("rule-add"));
		const rules = store.getState().form?.fields.find((f) => f.id === "claim_id")?.rules ?? [];
		expect(rules).toHaveLength(1);
		expect(rules[0]?.action).toBe("show");
	});

	it("renders the validation panel with issue counts", () => {
		const wf = sampleWorkflow();
		wf.initial_state = "ghost";
		const store = createDesignerStore({ workflow: wf });
		render(<Designer store={store} withReactFlow={false} initialTab="validation" />);
		expect(screen.getByTestId("validation-counts").textContent).toMatch(/errors/);
	});

	it("validation issue buttons navigate to the related node", () => {
		const wf: WorkflowDef = {
			...sampleWorkflow(),
			states: [
				...sampleWorkflow().states,
				{ id: "lonely", name: "Lonely", kind: "manual_review" },
			],
		};
		const store = createDesignerStore({ workflow: wf });
		render(<Designer store={store} withReactFlow={false} initialTab="validation" />);

		fireEvent.click(screen.getByTestId("validation-issue-STATE_UNREACHABLE-0"));

		expect(screen.getByTestId("canvas-state-lonely")).toBeInTheDocument();
		expect(within(screen.getByTestId("property-panel")).getByText(/State: lonely/)).toBeInTheDocument();
	});

	it("simulates events from the simulation panel", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} initialTab="simulation" />);

		fireEvent.change(screen.getByTestId("simulation-events"), {
			target: { value: "begin_review, approve" },
		});
		expect(screen.getByTestId("simulation-final").textContent).toBe("closed");
		expect(screen.getByTestId("simulation-terminated").textContent).toBe("yes");
	});

	it("renders a two-version diff", () => {
		const before = sampleWorkflow();
		const after: WorkflowDef = {
			...before,
			name: "Renamed",
			states: [
				...before.states.filter((s) => s.id !== "in_review"),
				{ id: "in_review", name: "Reviewing", kind: "manual_review" },
			],
		};
		render(<DiffViewer before={before} after={after} />);
		expect(screen.getByTestId("diff-counts").textContent).toMatch(/~/);
		expect(screen.getAllByText(/modified/i).length).toBeGreaterThan(0);
		expect(screen.getByTestId("diff-modified-0")).toHaveAttribute("data-path", "name");
	});

	it("toggles undo/redo buttons based on temporal stack", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);

		const undo = screen.getByTestId("undo") as HTMLButtonElement;
		expect(undo.disabled).toBe(true);

		act(() => {
			store.getState().updateState("in_review", { name: "Reviewing" });
		});

		expect((screen.getByTestId("undo") as HTMLButtonElement).disabled).toBe(false);
	});

	it("syncs workflow prop changes when the designer owns its store", async () => {
		const initial = sampleWorkflow();
		const updated: WorkflowDef = {
			...sampleWorkflow(),
			states: sampleWorkflow().states.map((state) =>
				state.id === "submitted" ? { ...state, name: "Queued" } : state,
			),
		};
		const { rerender } = render(
			<Designer workflow={initial} withReactFlow={false} />,
		);

		rerender(<Designer workflow={updated} withReactFlow={false} />);

		await waitFor(() => {
			expect(screen.getByTestId("canvas-state-submitted")).toHaveTextContent("Queued");
		});
	});

	it("lets an injected host store own updates over workflow props", () => {
		const initial = sampleWorkflow();
		const updated: WorkflowDef = {
			...sampleWorkflow(),
			states: sampleWorkflow().states.map((state) =>
				state.id === "submitted" ? { ...state, name: "Queued" } : state,
			),
		};
		const store = createDesignerStore({ workflow: initial });
		const { rerender } = render(
			<Designer store={store} workflow={initial} withReactFlow={false} />,
		);

		rerender(<Designer store={store} workflow={updated} withReactFlow={false} />);

		expect(screen.getByTestId("canvas-state-submitted")).toHaveTextContent("Submitted");
		expect(store.getState().workflow.states[0]?.name).toBe("Submitted");
	});

	it("exposes stable host skinning hooks", () => {
		render(
			<Designer
				workflow={sampleWorkflow()}
				withReactFlow={false}
				className="host-skin"
				style={{ "--ff-designer-accent": "#008577" } as CSSProperties}
			/>,
		);

		const root = screen.getByTestId("ff-designer");
		expect(root).toHaveClass("ff-designer");
		expect(root).toHaveClass("host-skin");
		expect(root).toHaveStyle({ "--ff-designer-accent": "#008577" });
		expect(screen.getByTestId("designer-toolbar")).toHaveClass("ff-designer__toolbar");
		expect(screen.getByTestId("designer-main")).toHaveClass("ff-designer__main");
		expect(screen.getByTestId("tab-canvas")).toHaveClass("ff-designer__tab");
	});

	it("supports canvas keyboard shortcuts for select all, delete, undo, redo, and escape", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);

		fireEvent.keyDown(window, { key: "a", ctrlKey: true });
		fireEvent.keyDown(window, { key: "Delete" });
		expect(store.getState().workflow.states).toHaveLength(0);
		expect(store.temporal.getState().pastStates).toHaveLength(1);

		fireEvent.keyDown(window, { key: "z", ctrlKey: true });
		expect(store.getState().workflow.states).toHaveLength(3);

		fireEvent.keyDown(window, { key: "y", ctrlKey: true });
		expect(store.getState().workflow.states).toHaveLength(0);

		fireEvent.keyDown(window, { key: "z", ctrlKey: true });
		fireEvent.click(screen.getByTestId("canvas-state-submitted"));
		expect(
			within(screen.getByTestId("property-panel")).getByText(/State: submitted/),
		).toBeInTheDocument();
		fireEvent.keyDown(window, { key: "Escape" });
		expect(
			within(screen.getByTestId("property-panel")).getByText(/Select a state/),
		).toBeInTheDocument();
	});
});

describe("Designer status bar", () => {
	it("reports no unsaved changes until the workflow is edited, and the validation count opens the validation tab", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);

		expect(screen.getByTestId("status-unsaved")).toHaveTextContent("none");

		fireEvent.click(screen.getByTestId("canvas-state-in_review"));
		fireEvent.change(screen.getByTestId("state-name-input") as HTMLInputElement, {
			target: { value: "Renamed" },
		});
		fireEvent.click(screen.getByTestId("state-name-commit"));
		expect(screen.getByTestId("status-unsaved")).toHaveTextContent("unsaved");

		fireEvent.click(screen.getByTestId("status-validation"));
		expect(screen.getByTestId("tab-validation")).toHaveAttribute("aria-selected", "true");
	});
});

describe("Property panel breadcrumbs", () => {
	it("names the selected state, transition, or field as a path", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);

		fireEvent.click(screen.getByTestId("canvas-state-in_review"));
		expect(screen.getByTestId("property-breadcrumbs")).toHaveTextContent("Workflow / State: In review");
	});
});

describe("Canvas layout toggle", () => {
	it("switches between free and flowchart layouts without changing the workflow or its positions", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);
		const before = store.getState().workflow;
		const positionsBefore = JSON.stringify(store.getState().nodes);

		expect(screen.getByTestId("layout-free")).toHaveAttribute("aria-pressed", "true");
		fireEvent.click(screen.getByTestId("layout-flowchart"));
		expect(screen.getByTestId("layout-flowchart")).toHaveAttribute("aria-pressed", "true");
		fireEvent.click(screen.getByTestId("layout-free"));
		expect(screen.getByTestId("layout-free")).toHaveAttribute("aria-pressed", "true");

		expect(store.getState().workflow).toBe(before);
		expect(JSON.stringify(store.getState().nodes)).toBe(positionsBefore);
	});
});

describe("Status bar simulation result", () => {
	it("shows not run until the simulation tab reports a result", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);
		expect(screen.getByTestId("status-simulation")).toHaveTextContent("not run");

		fireEvent.click(screen.getByTestId("tab-simulation"));
		fireEvent.change(screen.getByTestId("simulation-events"), { target: { value: "begin_review" } });
		const final = screen.getByTestId("simulation-final").textContent;
		expect(screen.getByTestId("status-simulation")).toHaveTextContent(`at ${final}`);
		expect(screen.getByTestId("status-simulation")).not.toHaveTextContent("not run");
	});
});

describe("Diff viewer actions", () => {
	it("marks a state rename as cosmetic and reverts it to the baseline", () => {
		const baseline = sampleWorkflow();
		const edited = structuredClone(baseline);
		edited.states[0].name = "Renamed state";
		const store = createDesignerStore({ workflow: edited });
		render(<Designer store={store} compareTo={baseline} withReactFlow={false} />);

		fireEvent.click(screen.getByTestId("tab-diff"));
		const row = document.querySelector(`li[data-path="states/${baseline.states[0].id}"]`) as HTMLElement;
		expect(row).not.toBeNull();
		expect(row.querySelector("[data-testid^='diff-impact-']")).toHaveTextContent("cosmetic");

		fireEvent.click(within(row).getByRole("button", { name: "Revert" }));
		expect(store.getState().workflow.states[0].name).toBe(baseline.states[0].name);
	});

	it("flags a removed transition as breaking and toggles Accept", () => {
		const baseline = sampleWorkflow();
		const edited = structuredClone(baseline);
		edited.transitions = edited.transitions.slice(1);
		const store = createDesignerStore({ workflow: edited });
		render(<Designer store={store} compareTo={baseline} withReactFlow={false} />);

		fireEvent.click(screen.getByTestId("tab-diff"));
		expect(screen.getByTestId("diff-breaking-count")).toHaveTextContent("1 breaking");

		const accept = screen.getAllByRole("button", { name: "Accept" })[0];
		fireEvent.click(accept);
		expect(screen.getByRole("button", { name: "Unaccept" })).toBeInTheDocument();
	});
});

describe("Simulation scenarios", () => {
	it("reports pass and fail per scenario line and flags malformed lines", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);
		fireEvent.click(screen.getByTestId("tab-simulation"));
		fireEvent.change(screen.getByTestId("scenario-input"), {
			target: { value: "ok | begin_review | in_review\nbad | begin_review | draft\nmalformed" },
		});
		expect(screen.getByTestId("scenario-row-0")).toHaveAttribute("data-passed", "true");
		expect(screen.getByTestId("scenario-row-1")).toHaveAttribute("data-passed", "false");
		expect(screen.getByRole("alert")).toHaveTextContent("line 3");
	});
});

describe("Form builder guardrails", () => {
	it("lists form problems in the builder as they happen", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow(), form: sampleForm() });
		render(<Designer store={store} withReactFlow={false} />);
		fireEvent.click(screen.getByTestId("tab-form"));
		expect(screen.queryByTestId("form-guardrails")).toBeNull();

		act(() => {
			store.getState().addField({ id: "Not Valid", label: "", kind: "enum", options: [] });
		});
		expect(screen.getByTestId("form-guardrail-FORM_BAD_FIELD_ID")).toHaveAttribute("data-severity", "error");
		expect(screen.getByTestId("form-guardrail-FORM_NO_OPTIONS")).toHaveAttribute("data-severity", "error");
	});
});

describe("Read-only mode", () => {
	it("disables editing controls, keeps tabs usable, and ignores editing shortcuts", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow(), form: sampleForm() });
		render(<Designer store={store} readOnly withReactFlow={false} />);
		expect(screen.getByTestId("designer-readonly")).toHaveTextContent("Read-only");

		fireEvent.click(screen.getByTestId("canvas-state-in_review"));
		expect(screen.getByTestId("state-name-input")).toBeDisabled();

		fireEvent.click(screen.getByTestId("tab-simulation"));
		expect(screen.getByTestId("simulation-events")).not.toBeDisabled();

		act(() => {
			store.getState().updateState("in_review", { name: "Changed by host" });
		});
		fireEvent.keyDown(window, { key: "z", ctrlKey: true });
		expect(store.getState().workflow.states.find((st) => st.id === "in_review")?.name).toBe("Changed by host");
	});

	it("does not show the banner or disable controls when editable", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);
		expect(screen.queryByTestId("designer-readonly")).toBeNull();
	});
});

describe("Version advice in the diff tab", () => {
	it("warns on unbumped breaking changes and bumps the version through the store", () => {
		const baseline = sampleWorkflow();
		const edited = structuredClone(baseline);
		edited.transitions = edited.transitions.slice(1);
		const store = createDesignerStore({ workflow: edited });
		render(<Designer store={store} compareTo={baseline} withReactFlow={false} />);

		fireEvent.click(screen.getByTestId("tab-diff"));
		expect(screen.getByTestId("diff-version-advice")).toHaveTextContent("breaking change");
		fireEvent.click(screen.getByTestId("diff-bump-version"));
		expect(store.getState().workflow.version).toBe(baseline.version + 1);
		expect(screen.queryByTestId("diff-version-advice")).toBeNull();
	});
});

describe("Role permissions and runtime overview", () => {
	const summary = {
		scope: "workflow" as const,
		activeInstances: 5,
		failedFires: 2,
		pendingTimers: 1,
		instancesByState: { in_review: 3, submitted: 1, retired_state: 1 },
		asOf: "2026-12-05T10:00:00Z",
	};

	it("shows the overview tab only when the host supplies a summary", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		const { unmount } = render(<Designer store={store} withReactFlow={false} />);
		expect(screen.queryByTestId("tab-overview")).toBeNull();
		unmount();

		render(<Designer store={store} withReactFlow={false} runtimeSummary={summary} />);
		fireEvent.click(screen.getByTestId("tab-overview"));
		expect(screen.getByTestId("overview-active")).toHaveTextContent("5");
		expect(screen.getByTestId("overview-state-in_review")).toHaveTextContent("3");
		// A state id that is no longer in the workflow still appears, so no instances are hidden.
		expect(screen.getByTestId("overview-state-retired_state")).toHaveTextContent("retired_state (not in this workflow)");
	});

	it("shows unreported figures as not reported and says when counts are tenant-wide", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(
			<Designer
				store={store}
				withReactFlow={false}
				runtimeSummary={{ scope: "tenant", activeInstances: 7, failedFires: 0, pendingTimers: null, instancesByState: null, asOf: "2026-12-05T10:00:00Z" }}
			/>,
		);
		fireEvent.click(screen.getByTestId("tab-overview"));
		expect(screen.getByTestId("overview-timers")).toHaveTextContent("not reported");
		expect(screen.getByTestId("overview-failed")).toHaveTextContent("0");
		expect(screen.queryByTestId("overview-by-state")).toBeNull();
		expect(screen.getByTestId("overview-scope")).toHaveTextContent("every workflow in this tenant");
	});

	it("treats edit: false as read-only", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} permissions={{ edit: false }} />);
		expect(screen.getByTestId("designer-readonly")).toBeInTheDocument();
	});

	it("hides the simulation tab and the version bump when the role lacks those rights", () => {
		const baseline = sampleWorkflow();
		const edited = structuredClone(baseline);
		edited.transitions = edited.transitions.slice(1);
		const store = createDesignerStore({ workflow: edited });
		render(
			<Designer
				store={store}
				compareTo={baseline}
				withReactFlow={false}
				permissions={{ simulate: false, manageVersions: false }}
			/>,
		);
		expect(screen.queryByTestId("tab-simulation")).toBeNull();
		fireEvent.click(screen.getByTestId("tab-diff"));
		expect(screen.getByTestId("diff-version-advice")).toBeInTheDocument();
		expect(screen.queryByTestId("diff-bump-version")).toBeNull();
	});
});

describe("Role resolution", () => {
	it("applies the signed-in role's permissions and treats an unknown role as read-only", () => {
		const roles = { editor: { edit: true, manageVersions: false, simulate: true } };
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		const { unmount } = render(<Designer store={store} withReactFlow={false} roles={roles} role="editor" />);
		expect(screen.queryByTestId("designer-readonly")).toBeNull();
		unmount();

		render(<Designer store={store} withReactFlow={false} roles={roles} role="stranger" />);
		expect(screen.getByTestId("designer-readonly")).toBeInTheDocument();
	});
});

describe("Tab keyboard pattern", () => {
	it("exposes tabs with aria-selected and moves between them with arrow keys", () => {
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} />);
		const canvasTab = screen.getByTestId("tab-canvas");
		expect(canvasTab).toHaveAttribute("role", "tab");
		expect(canvasTab).toHaveAttribute("aria-selected", "true");
		expect(screen.getByTestId("tab-form")).toHaveAttribute("tabindex", "-1");

		fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowRight" });
		expect(screen.getByTestId("tab-form")).toHaveAttribute("aria-selected", "true");
		expect(document.activeElement).toBe(screen.getByTestId("tab-form"));

		fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowLeft" });
		fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowLeft" });
		expect(screen.getByTestId("tab-diff")).toHaveAttribute("aria-selected", "true");
	});
});

describe("Runtime overview fetches from the host", () => {
	it("fetches the workflow overview when the tab opens and shows the figures", async () => {
		const seen: string[] = [];
		const fetchStub = (async (url: string) => {
			seen.push(url);
			return new Response(
				JSON.stringify({
					stats: { active_instances: 9, error_instances: 0 },
					workflow: { key: "claim", active_instances: 4, error_instances: 1, instances_by_state: { in_review: 4 } },
				}),
				{ status: 200 },
			);
		}) as unknown as typeof fetch;
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(
			<Designer store={store} withReactFlow={false} runtime={{ baseUrl: "https://ff.example", workflowKey: "claim", fetch: fetchStub }} />,
		);
		expect(seen).toEqual([]);

		fireEvent.click(screen.getByTestId("tab-overview"));
		expect(await screen.findByTestId("overview-active")).toHaveTextContent("4");
		expect(seen).toEqual(["https://ff.example/api/overview?workflow_key=claim"]);
		expect(screen.getByTestId("overview-scope")).toHaveTextContent("Counts cover this workflow");
	});

	it("shows an alert, not empty figures, when the request fails", async () => {
		const fetchStub = (async () => new Response("down", { status: 503 })) as unknown as typeof fetch;
		const store = createDesignerStore({ workflow: sampleWorkflow() });
		render(<Designer store={store} withReactFlow={false} runtime={{ baseUrl: "https://ff.example", fetch: fetchStub }} />);
		fireEvent.click(screen.getByTestId("tab-overview"));
		expect(await screen.findByTestId("overview-error")).toHaveTextContent("HTTP 503");
		expect(screen.queryByTestId("runtime-overview")).toBeNull();
	});
});
