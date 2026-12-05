import type { JSX } from "react";

import type { WorkflowRuntimeSummary } from "./Designer.js";
import type { WorkflowDef } from "./types.js";

export interface RuntimeOverviewProps {
	workflow: WorkflowDef;
	summary: WorkflowRuntimeSummary;
}

/**
 * Shows how instances of this workflow are distributed across its states. The
 * figures come from the host, so this view only displays them. Counts for state
 * ids that are no longer in the workflow are listed separately, so a renamed or
 * removed state cannot hide instances.
 */
export const RuntimeOverview = ({ workflow, summary }: RuntimeOverviewProps): JSX.Element => {
	const names = new Map(workflow.states.map((s) => [s.id, s.name || s.id]));
	const rows = Object.entries(summary.instancesByState)
		.map(([id, count]) => ({ id, label: names.get(id) ?? `${id} (not in this workflow)`, count }))
		.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));

	return (
		<section data-testid="runtime-overview" aria-label="Runtime overview" style={{ display: "grid", gap: 10, padding: 12 }}>
			<h4 style={{ margin: 0 }}>Runtime overview</h4>
			<p style={{ margin: 0, fontSize: 12, color: "#475569" }}>Figures as of <time dateTime={summary.asOf}>{summary.asOf}</time>.</p>
			<dl data-testid="overview-totals" style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 12px", margin: 0 }}>
				<dt>Active instances</dt>
				<dd data-testid="overview-active">{summary.activeInstances}</dd>
				<dt>Failed fires</dt>
				<dd data-testid="overview-failed" style={{ color: summary.failedFires > 0 ? "#b91c1c" : undefined }}>{summary.failedFires}</dd>
				<dt>Pending timers</dt>
				<dd data-testid="overview-timers">{summary.pendingTimers}</dd>
			</dl>
			<table data-testid="overview-by-state" style={{ borderCollapse: "collapse", fontSize: 13, justifySelf: "start", minWidth: 260 }}>
				<thead>
					<tr>
						<th scope="col" style={{ textAlign: "left", paddingRight: 16 }}>State</th>
						<th scope="col" style={{ textAlign: "right" }}>Instances</th>
					</tr>
				</thead>
				<tbody>
					{rows.map((row) => (
						<tr key={row.id} data-testid={`overview-state-${row.id}`}>
							<td style={{ paddingRight: 16 }}>{row.label}</td>
							<td style={{ textAlign: "right" }}>{row.count}</td>
						</tr>
					))}
				</tbody>
			</table>
		</section>
	);
};
