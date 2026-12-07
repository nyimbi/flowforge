import { describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

import { applyWorkflowToDoc, exchangeUpdates, fromYDoc } from "../src/collab/yjsDoc";
import { createCollabProvider, remoteUsers, roomName } from "../src/collab/provider";
import { selectionOf, setSelection } from "../src/collab/presence";

class FakeAwareness {
  private states = new Map<number, Record<string, unknown>>();
  setLocalStateField(field: string, value: unknown) {
    this.states.set(1, { ...this.states.get(1), [field]: value });
  }
  getLocalState() { return this.states.get(1); }
  getStates() { return this.states; }
}

vi.mock("y-websocket", () => ({
  WebsocketProvider: class {
    awareness = new FakeAwareness();
    constructor(public url: string, public room: string, public doc: Y.Doc) {}
  },
}));

describe("CRDT collaboration", () => {
  it("converges concurrent edits without a server", () => {
    const left = new Y.Doc();
    const right = new Y.Doc();
    applyWorkflowToDoc(left, [{ id: "a", name: "A", kind: "automatic" }], []);
    applyWorkflowToDoc(right, [{ id: "b", name: "B", kind: "manual_review" }], [
      { id: "t1", event: "go", from_state: "a", to_state: "b" },
    ]);
    exchangeUpdates(left, right);
    expect(fromYDoc(left)).toEqual(fromYDoc(right));
    expect(fromYDoc(left).states).toHaveLength(2);
    expect(fromYDoc(left).transitions).toHaveLength(1);
  });

  it("uses tenant-scoped rooms and presence selection", () => {
    expect(roomName("t1", "wf-1")).toBe("tenant/t1/workflow/wf-1");
    const doc = new Y.Doc();
    const provider = createCollabProvider("ws://localhost:1234", "room", doc, {
      name: "Ada", color: "#f00",
    });
    expect((provider as unknown as { room: string }).room).toBe("room");
    expect(remoteUsers(provider)[0]?.name).toBe("Ada");
    setSelection(provider, "a");
    expect(selectionOf(provider, 1)).toBe("a");
    setSelection(provider, null);
    expect(selectionOf(provider, 1)).toBeNull();
    expect(selectionOf(provider, 99)).toBeNull();
  });
});
