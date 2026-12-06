import { describe, expect, it, vi } from "vitest";

import {
  StateResync,
  backoffMs,
  fetchSinceSeq,
  parseSseEvents,
  type SocketLike,
  type StateEvent,
} from "../src/realtime";

const sockets: FakeSocket[] = [];

class FakeSocket implements SocketLike {
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;

  constructor(public readonly url: string) {
    sockets.push(this);
  }

  emit(seq: number, state = `s${seq}`): void {
    const event: StateEvent = { seq, instance_id: "i1", state };
    this.onmessage?.({ data: JSON.stringify(event) });
  }

  drop(): void {
    this.onclose?.();
  }

  close(): void {
    this.closed = true;
  }
}

function makeClient(overrides: Partial<ConstructorParameters<typeof StateResync>[0]> = {}) {
  const delays: number[] = [];
  const fetchSince = vi.fn(async (_instanceId: string, sinceSeq: number): Promise<StateEvent[]> => {
    return [6, 7, 8].map((seq) => ({ seq, instance_id: "i1", state: `s${seq}` }));
  });
  const client = new StateResync(
    {
      openSocket: (url: string) => new FakeSocket(url),
      fetchSince,
      delay: async (ms: number) => { delays.push(ms); },
      ...overrides,
    },
    "i1",
    "ws://test/stream",
  );
  return { client, delays, fetchSince };
}

describe("realtime resync (U5-4)", () => {
  it("reconnects from the stored seq with no duplicate and no gap", async () => {
    sockets.length = 0;
    const { client, delays, fetchSince } = makeClient();
    client.connect();

    for (let seq = 1; seq <= 5; seq += 1) sockets[0].emit(seq);
    sockets[0].emit(5, "replayed-old"); // live replay of an already-seen seq
    sockets[0].drop();

    await vi.waitFor(() => expect(sockets.length).toBe(2));
    expect(fetchSince).toHaveBeenCalledWith("i1", 5);
    expect(delays).toEqual([1000]);

    sockets[1].emit(9);
    expect(client.seqs).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(client.states).not.toContain("replayed-old");
    client.close();
    expect(sockets[1].closed).toBe(true);
  });

  it("canary: removing the seq filter emits a duplicate", () => {
    sockets.length = 0;
    const { client } = makeClient({ dropDuplicates: false });
    client.ingest({ seq: 5, instance_id: "i1", state: "original" });
    const replayed = client.ingest({ seq: 5, instance_id: "i1", state: "replayed" });
    expect(replayed).toBe(true);
    expect(client.seqs).toEqual([5, 5]);

    const filtered = makeClient().client;
    filtered.ingest({ seq: 5, instance_id: "i1", state: "original" });
    expect(filtered.ingest({ seq: 5, instance_id: "i1", state: "replayed" })).toBe(false);
    expect(filtered.seqs).toEqual([5]);
  });

  it("backs off 1,2,4,8,16,30 seconds forever", () => {
    expect([0, 1, 2, 3, 4, 5, 6, 99].map(backoffMs)).toEqual([
      1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000,
    ]);
  });

  it("parses SSE frames from the real endpoint shape", async () => {
    const sse = [
      'event: instance\ndata: {"seq":6,"instance_id":"i1","state":"s6"}\n\n',
      'event: instance\ndata: {"seq":7,"instance_id":"i1","state":"s7"}\n\n',
    ].join("");
    expect(parseSseEvents(sse).map((e) => e.seq)).toEqual([6, 7]);

    const fetchImpl = vi.fn(async () => ({
      ok: true,
      status: 200,
      text: async () => sse,
    })) as unknown as typeof fetch;
    const missed = await fetchSinceSeq("http://test/flowforge", "i1", 5, fetchImpl);
    expect(missed.map((e) => e.seq)).toEqual([6, 7]);
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://test/flowforge/instances/i1/events?since_seq=5",
      { headers: { accept: "text/event-stream" } },
    );
  });

  it("surfaces HTTP failures from the resync endpoint", async () => {
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 503 })) as unknown as typeof fetch;
    await expect(fetchSinceSeq("http://test", "i1", 0, fetchImpl)).rejects.toThrow("503");
  });
});
