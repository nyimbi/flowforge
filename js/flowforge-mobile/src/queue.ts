/** Framework-agnostic offline action queue shared by PWA and native clients. */

export interface StorageLike {
  getItem(key: string): string | null | Promise<string | null>;
  setItem(key: string, value: string): void | Promise<void>;
  removeItem(key: string): void | Promise<void>;
}

export interface QueuedAction {
  id: string;
  kind: "claim" | "complete";
  taskId: string;
  payload: Record<string, unknown>;
  createdAt: number;
}

export const QUEUE_KEY = "flowforge.mobile.queue.v1";

export async function enqueueIn(
  storage: StorageLike,
  action: Pick<QueuedAction, "kind" | "taskId"> & { payload?: Record<string, unknown> },
  now: number = Date.now(),
): Promise<QueuedAction[]> {
  const current = await readQueueFrom(storage);
  const queued: QueuedAction = {
    id: `${now}-${current.length}`,
    kind: action.kind,
    taskId: action.taskId,
    payload: action.payload ?? {},
    createdAt: now,
  };
  current.push(queued);
  await storage.setItem(QUEUE_KEY, JSON.stringify(current));
  return current;
}

export async function readQueueFrom(storage: StorageLike): Promise<QueuedAction[]> {
  const raw = await storage.getItem(QUEUE_KEY);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as QueuedAction[]) : [];
  } catch {
    return [];
  }
}

export async function clearQueueIn(storage: StorageLike): Promise<void> {
  await storage.removeItem(QUEUE_KEY);
}

export async function syncQueueWith(
  storage: StorageLike,
  send: (action: QueuedAction) => Promise<void>,
): Promise<{ sent: number; pending: number }> {
  const pending = await readQueueFrom(storage);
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
  if (remaining.length) await storage.setItem(QUEUE_KEY, JSON.stringify(remaining));
  else await clearQueueIn(storage);
  return { sent, pending: remaining.length };
}
