import { describe, it, expect } from "vitest";
import { parseBpmnName } from "../../src/modeller/bpmn/import";
import { toBpmn } from "../../src/modeller/bpmn/export";

describe("bpmn", () => {
  it("parseBpmnName", () => {
    expect(parseBpmnName('<bpmn:process id="p1" name="Foo"/>')).toBe("Foo");
  });
  it("toBpmn", () => {
    expect(toBpmn("Bar")).toContain("Bar");
  });
});
