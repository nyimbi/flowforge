import { describe, expect, it } from "vitest";

import { fetchOverviewSummary, summaryFromOverview } from "../src/runtimeSummary.js";

const payload = {
	stats: { total_instances: 40, active_instances: 12, error_instances: 3, pending_tasks: 4, audit_today: 9, outbox_backlog: 0 },
};

describe("summaryFromOverview", () => {
	it("maps the overview stats and marks the figures as tenant-wide", () => {
		const summary = summaryFromOverview(payload, "2026-12-05T10:00:00.000Z");
		expect(summary).toEqual({
			scope: "tenant",
			activeInstances: 12,
			failedFires: 3,
			pendingTimers: null,
			instancesByState: null,
			asOf: "2026-12-05T10:00:00.000Z",
		});
	});
});

describe("fetchOverviewSummary", () => {
	it("requests /api/overview under the base URL and maps the response", async () => {
		const seen: string[] = [];
		const fetchStub = (async (url: string) => {
			seen.push(url);
			return new Response(JSON.stringify(payload), { status: 200, headers: { "content-type": "application/json" } });
		}) as unknown as typeof fetch;
		const summary = await fetchOverviewSummary("https://ff.example/", fetchStub, () => new Date("2026-12-05T10:00:00Z"));
		expect(seen).toEqual(["https://ff.example/api/overview"]);
		expect(summary.activeInstances).toBe(12);
		expect(summary.asOf).toBe("2026-12-05T10:00:00.000Z");
	});

	it("throws on a non-success response rather than showing empty figures", async () => {
		const fetchStub = (async () => new Response("nope", { status: 503 })) as unknown as typeof fetch;
		await expect(fetchOverviewSummary("https://ff.example", fetchStub)).rejects.toThrow("HTTP 503");
	});
});

describe("workflow-scoped overview", () => {
	const scoped = {
		...payload,
		workflow: { key: "claim", active_instances: 6, error_instances: 1, instances_by_state: { in_review: 3, closed: 1 } },
	};

	it("maps the workflow block as this workflow's figures, with the per-state breakdown", () => {
		const summary = summaryFromOverview(scoped, "2026-12-05T10:00:00.000Z");
		expect(summary).toEqual({
			scope: "workflow",
			activeInstances: 6,
			failedFires: 1,
			pendingTimers: null,
			instancesByState: { in_review: 3, closed: 1 },
			asOf: "2026-12-05T10:00:00.000Z",
		});
	});

	it("requests the workflow_key filter when a workflow is named", async () => {
		const seen: string[] = [];
		const fetchStub = (async (url: string) => {
			seen.push(url);
			return new Response(JSON.stringify(scoped), { status: 200 });
		}) as unknown as typeof fetch;
		const summary = await fetchOverviewSummary("https://ff.example", fetchStub, () => new Date("2026-12-05T10:00:00Z"), "claim review");
		expect(seen).toEqual(["https://ff.example/api/overview?workflow_key=claim%20review"]);
		expect(summary.scope).toBe("workflow");
	});
});
