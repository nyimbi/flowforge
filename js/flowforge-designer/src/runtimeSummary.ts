import type { WorkflowRuntimeSummary } from "./Designer.js";

/** The fields of the flowforge-fastapi `/api/overview` response that the designer reads. */
export interface OverviewPayload {
	stats: {
		active_instances: number;
		error_instances: number;
		pending_tasks?: number;
		outbox_backlog?: number;
	};
	/** Present only when the request named a workflow_key. */
	workflow?: {
		key: string;
		active_instances: number;
		error_instances: number;
		instances_by_state: Record<string, number>;
	};
}

/**
 * Maps the host's `/api/overview` response to the overview tab's summary. With a
 * `workflow` block the counts are that workflow's, and per-state counts are
 * included. Without one, the figures are tenant-wide and the per-state breakdown
 * is null. Pending timers are not reported by the API, so they are always null.
 * The designer must not present tenant totals as one workflow's figures.
 */
export const summaryFromOverview = (payload: OverviewPayload, asOf: string): WorkflowRuntimeSummary => {
	if (payload.workflow) {
		return {
			scope: "workflow",
			activeInstances: payload.workflow.active_instances,
			failedFires: payload.workflow.error_instances,
			pendingTimers: null,
			instancesByState: payload.workflow.instances_by_state,
			asOf,
		};
	}
	return {
		scope: "tenant",
		activeInstances: payload.stats.active_instances,
		failedFires: payload.stats.error_instances,
		pendingTimers: null,
		instancesByState: null,
		asOf,
	};
};

/**
 * Fetches `/api/overview` from the host. Pass `workflowKey` to scope the counts to
 * one workflow definition. The caller supplies the base URL and fetch implementation.
 */
export const fetchOverviewSummary = async (
	baseUrl: string,
	fetchImpl: typeof fetch = fetch,
	now: () => Date = () => new Date(),
	workflowKey?: string,
): Promise<WorkflowRuntimeSummary> => {
	const query = workflowKey ? `?workflow_key=${encodeURIComponent(workflowKey)}` : "";
	const response = await fetchImpl(`${baseUrl.replace(/\/$/, "")}/api/overview${query}`, {
		headers: { accept: "application/json" },
	});
	if (!response.ok) {
		throw new Error(`overview request failed with HTTP ${response.status}`);
	}
	return summaryFromOverview((await response.json()) as OverviewPayload, now().toISOString());
};

/** Ops overview embed view model (M5 U5-9). */
export interface OpsOverviewEmbed {
  total_instances: number;
  active_instances: number;
  outbox_backlog: number;
}

export function embedOverview(stats: Record<string, number>): OpsOverviewEmbed {
  return {
    total_instances: stats.total_instances ?? 0,
    active_instances: stats.active_instances ?? 0,
    outbox_backlog: stats.outbox_backlog ?? 0,
  };
}
