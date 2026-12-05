import { useEffect, useMemo, useState, type JSX } from "react";

import { parseScenarios, runScenarios } from "./scenarios.js";
import { simulate } from "./simulation.js";
import type { DesignerStore } from "./store.js";

export interface SimulationSummary {
	finalState: string | null;
	terminated: boolean;
	blockedReason: string | null;
}

export interface SimulationPanelProps {
	store: DesignerStore;
	/** Called after each run so the designer can show the last result. */
	onResult?: (summary: SimulationSummary) => void;
}

const blockedLabel = (reason: string, availableEvents: string[]): string => {
	switch (reason) {
		case "no_matching_transition":
			return availableEvents.length === 0
				? "This state has no outgoing transitions."
				: "No transition matches this event from this state.";
		case "max_steps":
			return "Stopped at max step limit.";
		case "terminal":
			return "Workflow reached a terminal state.";
		default:
			return reason;
	}
};

export const SimulationPanel = ({ store, onResult }: SimulationPanelProps): JSX.Element => {
	const workflow = store((s) => s.workflow);
	const [eventsText, setEventsText] = useState("");

	const events = useMemo(
		() =>
			eventsText
				.split(/[\s,]+/)
				.map((e) => e.trim())
				.filter(Boolean),
		[eventsText],
	);
	const result = useMemo(() => simulate(workflow, { events }), [workflow, events]);
	const available = useMemo(() => {
		const state = result.final_state ?? workflow.initial_state;
		if (!state) return [] as string[];
		return Array.from(
			new Set(
				workflow.transitions
					.filter((t) => t.from === state)
					.map((t) => t.event)
					.filter(Boolean),
			),
		);
	}, [result.final_state, workflow]);

	useEffect(() => {
		onResult?.({
			finalState: result.final_state ?? null,
			terminated: result.terminated,
			blockedReason: result.blocked?.reason ?? null,
		});
	}, [result, onResult]);

	const [scenarioText, setScenarioText] = useState("");
	const scenarioRun = useMemo(() => {
		const parsed = parseScenarios(scenarioText);
		return { ...parsed, outcomes: runScenarios(workflow, parsed.scenarios) };
	}, [scenarioText, workflow]);

	const appendEvent = (ev: string): void => {
		setEventsText((prev) => (prev.trim() ? `${prev.trim()} ${ev}` : ev));
	};

	return (
		<section data-testid="simulation-panel" aria-label="Simulation panel" style={{ display: "grid", gap: 10 }}>
			<h4 style={{ margin: 0 }}>Simulation</h4>
			<p style={{ margin: 0, color: "#475569", fontSize: 12 }}>
				Test event sequences. The simulator shows the path taken and explains why it stopped.
			</p>
			<label style={{ display: "grid", gap: 4 }}>
				<span>Events (comma- or whitespace-separated)</span>
				<textarea
					data-testid="simulation-events"
					value={eventsText}
					onChange={(e) => setEventsText(e.target.value)}
					rows={3}
					placeholder="e.g. submit approve"
				/>
			</label>
			{available.length > 0 ? (
				<div data-testid="simulation-available-events" style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
					<span style={{ fontSize: 12, color: "#475569" }}>Available from {result.final_state ?? workflow.initial_state}:</span>
					{available.map((ev) => (
						<button key={ev} type="button" data-testid={`simulation-add-${ev}`} onClick={() => appendEvent(ev)} style={{ fontSize: 12 }}>
							+ {ev}
						</button>
					))}
				</div>
			) : null}
			<details data-testid="simulation-scenarios" open={scenarioText.trim() !== ""}>
				<summary>Scenarios ({scenarioRun.outcomes.filter((o) => o.passed).length}/{scenarioRun.outcomes.length} passing)</summary>
				<p style={{ margin: "6px 0", fontSize: 12, color: "#475569" }}>
					One per line: <code>name | events | expected state</code>, or <code>terminated</code> to require a terminal state.
				</p>
				<textarea
					data-testid="scenario-input"
					aria-label="Scenarios"
					value={scenarioText}
					onChange={(e) => setScenarioText(e.target.value)}
					rows={4}
					placeholder={"happy path | begin_review approve | terminated"}
					style={{ width: "100%" }}
				/>
				{scenarioRun.errors.map((err) => (
					<div key={err} role="alert" style={{ color: "#b91c1c", fontSize: 12 }}>{err}</div>
				))}
				<ul data-testid="scenario-results" style={{ margin: "6px 0", paddingLeft: 20 }}>
					{scenarioRun.outcomes.map((o, idx) => (
						<li key={`${o.name}-${idx}`} data-testid={`scenario-row-${idx}`} data-passed={o.passed}>
							<strong>{o.passed ? "pass" : "fail"}</strong> {o.name}: expected <code>{o.expected}</code>, got <code>{o.actual ?? "(none)"}</code>
						</li>
					))}
				</ul>
			</details>
			<dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 12px", margin: 0 }}>
				<dt>Initial state</dt>
				<dd data-testid="simulation-initial">{workflow.initial_state || "(unset)"}</dd>
				<dt>Run timeout</dt>
				<dd data-testid="simulation-run-timeout">
					{workflow.execution?.timeout_seconds
						? `${workflow.execution.timeout_seconds} s, checked before any side effect is written`
						: "none"}
				</dd>
				<dt>Final state</dt>
				<dd data-testid="simulation-final">{result.final_state ?? "(none)"}</dd>
				<dt>Terminated</dt>
				<dd data-testid="simulation-terminated">{result.terminated ? "yes" : "no"}</dd>
			</dl>
			{result.blocked ? (
				<div data-testid="simulation-blocked" role="status" style={{ padding: 8, borderRadius: 6, background: result.terminated ? "#ecfdf5" : "#fff7ed", border: "1px solid #e5e7eb" }}>
					<strong>{result.terminated ? "Completed" : "Blocked"}:</strong> {blockedLabel(result.blocked.reason, result.blocked.availableEvents)}
					{result.blocked.reason === "no_matching_transition" && result.blocked.event ? (
						<div>Event <code>{result.blocked.event}</code> did not match. Available: {result.blocked.availableEvents.length ? result.blocked.availableEvents.map((e) => <code key={e} style={{ marginLeft: 4 }}>{e}</code>) : "(none)"}</div>
					) : null}
				</div>
			) : null}
			<ol data-testid="simulation-trace" style={{ margin: 0, paddingLeft: 20 }}>
				{result.trace.map((step, idx) => (
					<li key={idx} data-testid={`simulation-step-${idx}`}>
						{step.from} → <strong>{step.to}</strong> on <code>{step.event}</code>
						{step.policies?.map((p) => (
							<div key={p.kind} data-testid={`simulation-policy-${idx}-${p.kind}`} style={{ fontSize: 12, color: "#4b5563" }}>
								{p.kind}: {p.execution ? JSON.stringify(p.execution) : "no retry policy"}
							</div>
						))}
					</li>
				))}
			</ol>
		</section>
	);
};
