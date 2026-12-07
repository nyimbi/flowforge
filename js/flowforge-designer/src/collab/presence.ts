/** Presence helpers for collaborative editing (U25). */

import type { WebsocketProvider } from "y-websocket";
import type { CollabUser } from "./provider";

export function setSelection(provider: WebsocketProvider, selectedId: string | null): void {
  const current = provider.awareness.getLocalState()?.user as CollabUser | undefined;
  if (!current) return;
  provider.awareness.setLocalStateField("user", { ...current, selectedId: selectedId ?? undefined });
}

export function selectionOf(provider: WebsocketProvider, clientId: number): string | null {
  const state = provider.awareness.getStates().get(clientId);
  const user = state?.user as CollabUser | undefined;
  return user?.selectedId ?? null;
}
