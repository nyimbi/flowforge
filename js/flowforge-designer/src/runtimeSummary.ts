import type { WorkflowRuntimeSummary } from "./Designer.js";

/** The fields of the flowforge-fastapi `/api/overview` response that the designer reads. */
export interface OverviewPayload {
	stats: {
		active_instances: number;
		error_instances: number;
		pending_tasks?: number;
		outbox_backlog?: number;
	};
}

/**
 * Maps the host's `/api/overview` response to the overview tab's summary. That
 * endpoint is tenant-wide and reports no per-state or timer counts, so those
 * fields are null and the scope is "tenant". The designer must not present these
 * totals as one workflow's figures.
 */
export const summaryFromOverview = (payload: OverviewPayload, asOf: string): WorkflowRuntimeSummary => ({
	scope: "tenant",
	activeInstances: payload.stats.active_instances,
	failedFires: payload.stats.error_instances,
	pendingTimers: null,
	instancesByState: null,
	asOf,
});

/** Fetches `/api/overview` from the host. The caller supplies the base URL and fetch implementation. */
export const fetchOverviewSummary = async (
	baseUrl: string,
	fetchImpl: typeof fetch = fetch,
	now: () => Date = () => new Date(),
): Promise<WorkflowRuntimeSummary> => {
	const response = await fetchImpl(`${baseUrl.replace(/\/$/, "")}/api/overview`, {
		headers: { accept: "application/json" },
	});
	if (!response.ok) {
		throw new Error(`overview request failed with HTTP ${response.status}`);
	}
	return summaryFromOverview((await response.json()) as OverviewPayload, now().toISOString());
};
