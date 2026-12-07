import { expect, it } from "vitest";
import { clearQueueIn, enqueueIn, readQueueFrom, syncQueueWith } from "../src/queue";

class MemoryStorage {
  private data = new Map<string, string>();
  getItem(key: string) { return this.data.get(key) ?? null; }
  async setItem(key: string, value: string) { this.data.set(key, value); }
  async removeItem(key: string) { this.data.delete(key); }
}

it("queues, replays and keeps failures", async () => {
  const storage = new MemoryStorage();
  await enqueueIn(storage, { kind: "claim", taskId: "t1" }, 1000);
  await enqueueIn(storage, { kind: "complete", taskId: "t2" }, 1001);
  const queued = await readQueueFrom(storage);
  expect(queued.map((item) => item.id)).toEqual(["1000-0", "1001-1"]);

  let calls = 0;
  const result = await syncQueueWith(storage, async (action) => {
    calls += 1;
    if (action.taskId === "t1") throw new Error("offline");
  });
  expect(result).toEqual({ sent: 1, pending: 1 });
  expect(calls).toBe(2);
  expect((await readQueueFrom(storage)).map((item) => item.taskId)).toEqual(["t1"]);

  await clearQueueIn(storage);
  expect(await readQueueFrom(storage)).toEqual([]);
});
