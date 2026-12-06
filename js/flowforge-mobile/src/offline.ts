/** Durable offline action queue for the mobile task app. */

export interface QueuedAction {
	id: string;
	kind: "claim" | "complete";
	taskId: string;
	payload: Record<string, unknown>;
	createdAt: number;
}

export const QUEUE_KEY = "flowforge.mobile.queue.v1";

export function enqueue(
	action: Pick<QueuedAction, "kind" | "taskId"> & { payload?: Record<string, unknown> },
	storage: Storage = localStorage,
): QueuedAction[] {
	const queued: QueuedAction = {
		id: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
		kind: action.kind,
		taskId: action.taskId,
		payload: action.payload ?? {},
		createdAt: Date.now(),
	};
	const current = readQueue(storage);
	current.push(queued);
	storage.setItem(QUEUE_KEY, JSON.stringify(current));
	return current;
}

export function readQueue(storage: Storage = localStorage): QueuedAction[] {
	const raw = storage.getItem(QUEUE_KEY);
	if (!raw) return [];
	try {
		const parsed: unknown = JSON.parse(raw);
		return Array.isArray(parsed) ? (parsed as QueuedAction[]) : [];
	} catch {
		return [];
	}
}

export function clearQueue(storage: Storage = localStorage): void {
	storage.removeItem(QUEUE_KEY);
}

/** Replay queued actions in order; keep failures for the next sync. */
export async function syncQueue(
	send: (action: QueuedAction) => Promise<void>,
	storage: Storage = localStorage,
): Promise<{ sent: number; pending: number }> {
	const pending = readQueue(storage);
	let sent = 0;
	const remaining: QueuedAction[] = [];
	for (const action of pending) {
		try {
			await send(action);
			sent += 1;
		} catch {
			remaining.push(action);
		}
	}
	if (remaining.length) storage.setItem(QUEUE_KEY, JSON.stringify(remaining));
	else clearQueue(storage);
	return { sent, pending: remaining.length };
}
