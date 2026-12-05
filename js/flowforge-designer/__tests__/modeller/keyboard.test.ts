import { describe, it, expect } from "vitest";
import { mapKey } from "../../src/modeller/keyboard";

describe("keyboard", () => {
  it("maps undo", () => {
    expect(mapKey({ key: "z", metaKey: true })).toBe("undo");
  });
  it("maps delete", () => {
    expect(mapKey({ key: "Delete" })).toBe("delete");
  });
});
