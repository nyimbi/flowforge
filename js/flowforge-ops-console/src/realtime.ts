/** Seq-based live resync for the ops console (M5 U5-4). */

/** A streamed instance snapshot. `seq` is monotonic per instance. */
export interface StateEvent {
	seq: number;
	instance_id: string;
	state: string;
}

/** Minimal socket surface the client needs; a real WebSocket satisfies it. */
export interface SocketLike {
	onmessage: ((event: { data: string }) => void) | null;
	onclose: (() => void) | null;
	close(): void;
}

export interface ResyncDeps {
	openSocket: (url: string) => SocketLike;
	fetchSince: (instanceId: string, sinceSeq: number) => Promise<StateEvent[]>;
	delay?: (ms: number) => Promise<void>;
	/** Canary toggle: set false to demonstrate the duplicate the filter prevents. */
	dropDuplicates?: boolean;
}

/** 1, 2, 4, 8, 16, then 30 seconds forever (O-06). */
export const BACKOFF_MS: readonly number[] = [1000, 2000, 4000, 8000, 16000, 30000];

export function backoffMs(attempt: number): number {
	const index = Math.min(Math.max(Math.trunc(attempt), 0), BACKOFF_MS.length - 1);
	return BACKOFF_MS[index];
}

const defaultDelay = async (ms: number): Promise<void> =>
	new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Tracks the last seq seen for one instance and refuses any older snapshot.
 * On socket loss it fetches `since_seq=<last>`, then reconnects with backoff.
 */
export class StateResync {
	readonly events: StateEvent[] = [];
	private storedSeq = 0;
	private attempt = 0;
	private socket: SocketLike | null = null;

	constructor(
		private readonly deps: ResyncDeps,
		private readonly instanceId: string,
		private readonly url: string,
	) {}

	get lastSeq(): number {
		return this.storedSeq;
	}

	get seqs(): number[] {
		return this.events.map((event) => event.seq);
	}

	get states(): string[] {
		return this.events.map((event) => event.state);
	}

	/** Return false when the event was already seen; true when applied. */
	ingest(event: StateEvent): boolean {
		if (this.deps.dropDuplicates !== false && event.seq <= this.storedSeq) {
			return false;
		}
		this.storedSeq = event.seq;
		this.events.push(event);
		return true;
	}

	onMessage(raw: string): void {
		this.ingest(JSON.parse(raw) as StateEvent);
	}

	/** Replay missed snapshots from the HTTP endpoint after a disconnect. */
	async reconnect(): Promise<number> {
		const since = this.storedSeq;
		const missed = await this.deps.fetchSince(this.instanceId, since);
		for (const event of missed) this.ingest(event);
		return since;
	}

	connect(): void {
		const socket = this.deps.openSocket(this.url);
		this.socket = socket;
		socket.onmessage = (event) => this.onMessage(event.data);
		socket.onclose = () => void this.recover();
	}

	async recover(): Promise<void> {
		await this.reconnect();
		const wait = backoffMs(this.attempt++);
		await (this.deps.delay ?? defaultDelay)(wait);
		this.connect();
	}

	close(): void {
		this.socket?.close();
		this.socket = null;
	}
}

/** Parse the SSE frames produced by `/instances/{id}/events?since_seq=<n>`. */
export function parseSseEvents(text: string): StateEvent[] {
	const out: StateEvent[] = [];
	for (const block of text.split("\n\n")) {
		const data = block.split("\n").find((line) => line.startsWith("data: "));
		if (data === undefined) continue;
		out.push(JSON.parse(data.slice(6)) as StateEvent);
	}
	return out;
}

/** Fetch the missed snapshots for one instance from the real endpoint. */
export async function fetchSinceSeq(
	baseUrl: string,
	instanceId: string,
	sinceSeq: number,
	fetchImpl: typeof fetch = fetch,
): Promise<StateEvent[]> {
	const url = `${baseUrl.replace(/\/$/, "")}/instances/${encodeURIComponent(instanceId)}/events?since_seq=${sinceSeq}`;
	const response = await fetchImpl(url, { headers: { accept: "text/event-stream" } });
	if (!response.ok) {
		throw new Error(`resync request failed with HTTP ${response.status}`);
	}
	return parseSseEvents(await response.text());
}
