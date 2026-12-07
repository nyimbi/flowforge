/** WebSocket collaboration provider with presence (U25). */

import * as Y from "yjs";
import { WebsocketProvider } from "y-websocket";

export interface CollabUser {
  name: string;
  color: string;
  selectedId?: string;
}

export function createCollabProvider(
  url: string,
  room: string,
  doc: Y.Doc,
  user: CollabUser,
): WebsocketProvider {
  const provider = new WebsocketProvider(url, room, doc);
  provider.awareness.setLocalStateField("user", { ...user });
  return provider;
}

export function roomName(tenantId: string, workflowId: string): string {
  return `tenant/${tenantId}/workflow/${workflowId}`;
}

export function remoteUsers(provider: WebsocketProvider): CollabUser[] {
  const users: CollabUser[] = [];
  provider.awareness.getStates().forEach((state) => {
    const user = state.user as CollabUser | undefined;
    if (user?.name) users.push(user);
  });
  return users;
}
