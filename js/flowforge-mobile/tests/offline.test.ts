import { beforeEach, describe, expect, it } from "vitest";
import { QUEUE_KEY, clearQueue, enqueue, readQueue, syncQueue } from "../src/offline.js";

describe("offline queue", () => {
	beforeEach(() => localStorage.clear());

	it("enqueues in order and persists across instances", () => {
		enqueue({ kind: "claim", taskId: "t1" });
		enqueue({ kind: "complete", taskId: "t2", payload: { decision: "approve" } });
		const queue = readQueue();
		expect(queue.map((item) => item.kind)).toEqual(["claim", "complete"]);
		expect(queue[1]!.payload).toEqual({ decision: "approve" });
		expect(queue[0]!.createdAt).toBeGreaterThan(0);
		expect(JSON.parse(localStorage.getItem(QUEUE_KEY) ?? "[]")).toHaveLength(2);
	});

	it("keeps failed actions and clears on full success", async () => {
		enqueue({ kind: "claim", taskId: "t1" });
		enqueue({ kind: "complete", taskId: "t2" });
		const sent: string[] = [];
		const first = await syncQueue(async (action) => {
			sent.push(action.taskId);
			if (action.taskId === "t1") throw new Error("offline");
		});
		expect(first).toEqual({ sent: 1, pending: 1 });
		expect(sent).toEqual(["t1", "t2"]);
		expect(readQueue().map((item) => item.taskId)).toEqual(["t1"]);

		const second = await syncQueue(async () => undefined);
		expect(second).toEqual({ sent: 1, pending: 0 });
		expect(readQueue()).toEqual([]);
		expect(localStorage.getItem(QUEUE_KEY)).toBeNull();
	});

	it("tolerates corrupt or unrelated stored data", () => {
		localStorage.setItem(QUEUE_KEY, "not json");
		expect(readQueue()).toEqual([]);
		localStorage.setItem(QUEUE_KEY, '{"nope":true}');
		expect(readQueue()).toEqual([]);
		clearQueue();
		expect(readQueue()).toEqual([]);
	});
});
