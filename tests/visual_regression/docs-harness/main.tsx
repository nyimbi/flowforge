import * as React from "react";
import { createRoot } from "react-dom/client";

import { Designer } from "@flowforge/designer";
import { JtbdEditor, JobMap, JobMapAnimation, sampleBundle } from "@flowforge/jtbd-editor";
import { InstancesView, OverviewView, StuckView, TasksView } from "@flowforge/ops-console";
import { renderInbox } from "@flowforge/mobile";

type Page = "designer" | "jtbd-editor" | "jobmap" | "ops-console" | "mobile";

const workflow = {
	id: "wf-claim-intake",
	name: "Insurance claim intake",
	version: 3,
	description: "Submit, triage, decide, and close a claim",
	initial_state: "submitted",
	terminal_states: ["closed", "rejected"],
	states: [
		{ id: "submitted", name: "Submitted", kind: "automatic" },
		{ id: "triage", name: "Triage", kind: "manual_review", assignee_role: "adjuster", form_id: "claim-review" },
		{ id: "review", name: "Review", kind: "manual_review", assignee_role: "supervisor" },
		{ id: "payment", name: "Payment", kind: "automatic" },
		{ id: "closed", name: "Closed", kind: "terminal_success" },
		{ id: "rejected", name: "Rejected", kind: "terminal_fail" },
	],
	transitions: [
		{ id: "t1", from: "submitted", to: "triage", event: "start_triage" },
		{ id: "t2", from: "triage", to: "review", event: "escalate", required_role: "adjuster" },
		{ id: "t3", from: "triage", to: "payment", event: "approve", required_role: "adjuster" },
		{ id: "t4", from: "review", to: "payment", event: "approve", required_role: "supervisor" },
		{ id: "t5", from: "review", to: "rejected", event: "reject", required_role: "supervisor" },
		{ id: "t6", from: "payment", to: "closed", event: "paid" },
	],
} as never;

const fakeFetch = (async () => ({
	ok: true,
	status: 200,
	json: async () => ({
		items: [
			{ id: "task-1", status: "open", state: "triage" },
			{ id: "task-2", status: "claimed", state: "review" },
		],
	}),
})) as unknown as typeof fetch;

function Shell({ children, label, tight = false }: {
	children: React.ReactNode;
	label: string;
	tight?: boolean;
}) {
	return (
		<div className="shell">
			<header className="shell-header">
				<span className="shell-brand">flowforge</span>
				<span className="shell-tag">{label}</span>
			</header>
			<div className={tight ? "shell-body tight" : "shell-body"}>{children}</div>
		</div>
	);
}

function DesignerPage() {
	return (
		<Shell label="Visual workflow editor" tight>
			<div className="designer-shell"><Designer workflow={workflow} /></div>
		</Shell>
	);
}

function JtbdEditorPage() {
	return (
		<Shell label="JTBD editor">
			<div className="jtbd-shell">
				<JtbdEditor bundle={sampleBundle()} onChange={() => undefined} />
			</div>
		</Shell>
	);
}

function JobMapPage() {
	return (
		<Shell label="JTBD job map and replay">
			<div className="jobmap-shell">
				<JobMap bundle={sampleBundle()} withReactFlow={false} />
				<JobMapAnimation bundle={sampleBundle()} tickMs={400} withReactFlow={false} />
			</div>
		</Shell>
	);
}

function OpsPage() {
	return (
		<Shell label="Operations console">
			<div className="ops-shell">
				<div className="ops-card">
					<OverviewView stats={{ active_instances: 128, error_instances: 3, outbox_backlog: 7, throughput_24h: 412, breach_24h: 4 }} />
				</div>
				<div className="ops-card"><TasksView fetchImpl={fakeFetch} /></div>
				<div className="ops-card"><InstancesView fetchImpl={fakeFetch} /></div>
				<div className="ops-card"><StuckView fetchImpl={fakeFetch} /></div>
			</div>
		</Shell>
	);
}

function MobilePage() {
	const ref = React.useRef<HTMLDivElement | null>(null);
	React.useEffect(() => {
		if (!ref.current) return;
		const view = renderInbox(
			[
				{ id: "t1", title: "Review insurance claim", assignee: null, state: "triage" },
				{ id: "t2", title: "Approve payment", assignee: "ada", state: "review" },
			],
			{ claim: async () => undefined, complete: async () => undefined },
			async () => undefined,
		);
		ref.current.appendChild(view.element);
	}, []);
	return (
		<Shell label="Mobile task app">
			<div className="mobile-shell" ref={ref} />
		</Shell>
	);
}

function route(): React.ReactElement {
	const name = window.location.pathname.replace(/^\//, "") as Page;
	switch (name) {
		case "designer": return <DesignerPage />;
		case "jtbd-editor": return <JtbdEditorPage />;
		case "jobmap": return <JobMapPage />;
		case "ops-console": return <OpsPage />;
		case "mobile": return <MobilePage />;
		default: return <Shell label="Not found"><p>Unknown screenshot route</p></Shell>;
	}
}

const rootNode = document.getElementById("root");
if (rootNode) {
	createRoot(rootNode).render(route());
	requestAnimationFrame(() => requestAnimationFrame(() => {
		document.body.dataset.screenshotReady = "1";
	}));
}
