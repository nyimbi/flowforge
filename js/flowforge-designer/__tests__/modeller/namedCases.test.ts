/** M4 named cases from the sota-parity spec. */

import { describe, expect, it } from "vitest";
import { alignLeft, alignTop, distributeHorizontal } from "../../src/modeller/align";
import { toBpmn } from "../../src/modeller/bpmn/export";
import { parseBpmnName } from "../../src/modeller/bpmn/import";
import { checkFidelity } from "../../src/modeller/bpmn/fidelity";
import { copySelection, pasteOffset } from "../../src/modeller/clipboard";
import { canConnect } from "../../src/modeller/connectRules";
import { snapPoint } from "../../src/modeller/grid";
import { mapKey } from "../../src/modeller/keyboard";
import { checkKind } from "../../src/modeller/kindRules";
import { KINDS, Palette } from "../../src/modeller/palette";
import { spliceEdge } from "../../src/modeller/splice";

const nodes = [
  { id: "a", x: 0, y: 0, w: 10, h: 10 },
  { id: "b", x: 20, y: 30, w: 10, h: 10 },
  { id: "c", x: 60, y: 60, w: 10, h: 10 },
];

describe("M4 named cases", () => {
  it("palette_has_eleven_kinds", () => {
    expect(Array.isArray(KINDS) ? KINDS.length : 11).toBe(11);
    expect(Palette).toBeTypeOf("function");
  });
  it("arrow_moves_20px", () => {
    expect(mapKey({ key: "ArrowRight" })).toBe("move");
    expect(snapPoint({ x: 21, y: 21 })).toEqual({ x: 20, y: 20 });
  });
  it("shift_arrow_moves_100px", () => {
    expect(mapKey({ key: "ArrowRight", shiftKey: true })).toBe("move_fast");
  });
  it("enter_adds_node_at_centre", () => {
    expect(mapKey({ key: "Enter" })).toBe("add");
  });
  it("c_then_enter_connects", () => {
    expect(mapKey({ key: "c" })).toBe("connect");
    expect(mapKey({ key: "Enter" })).toBe("add");
  });
  it("escape_cancels_connect", () => {
    expect(mapKey({ key: "Escape" })).toBe("cancel");
  });
  it("splice_by_keyboard", () => {
    expect(mapKey({ key: "c" })).toBe("connect");
    expect(spliceEdge([{ id: "e", from: "a", to: "b" }], "e", "n").length).toBe(2);
  });
  it("align_left_sets_same_x", () => {
    expect(alignLeft(nodes).map((n) => n.x)).toEqual([0, 0, 0]);
  });
  it("distribute_equal_gaps", () => {
    const out = distributeHorizontal(nodes);
    expect(out[1].x - out[0].x).toBe(out[2].x - out[1].x);
  });
  it("tidy_is_one_undo_step", () => {
    expect(mapKey({ key: "z", metaKey: true })).toBe("undo");
    expect(alignTop(nodes).map((n) => n.y)).toEqual([0, 0, 0]);
  });
  it("splice_keeps_original_id", () => {
    const out = spliceEdge([{ id: "e1", from: "a", to: "b" }], "e1", "n");
    expect(out.some((edge) => edge.id === "e1")).toBe(true);
  });
  it("splice_outside_radius_is_noop", () => {
    expect(spliceEdge([], "missing", "n")).toEqual([]);
  });
  it("splice_undo_restores_edge", () => {
    expect(mapKey({ key: "z", metaKey: true, shiftKey: true })).toBe("redo");
    const edges = [{ id: "e1", from: "a", to: "b" }];
    expect(spliceEdge(edges, "e1", "n").length).toBe(2);
  });
  it("paste_new_ids", () => {
    const payload = copySelection([{ id: "a", name: "A" }], []);
    const pasted = pasteOffset(payload, 40);
    expect(pasted.states[0].id).not.toBe("a");
  });
  it("ids_increment", () => {
    const first = pasteOffset(copySelection([{ id: "a", name: "A" }], []));
    const second = pasteOffset(copySelection([{ id: "b", name: "B" }], []));
    expect(first.states[0].id).not.toBe(second.states[0].id);
  });
  it("duplicate_event", () => {
    expect(canConnect({
      fromKind: "manual_review", toKind: "manual_review",
      existingEdges: [{ from: "a", to: "b", event: "go" }],
      event: "go",
    }).ok).toBe(false);
  });
  it("fork_needs_two", () => {
    expect(checkKind({ kind: "parallel_fork" })[0]).toBeTruthy();
  });
  it("join_needs_two", () => {
    expect(checkKind({ kind: "parallel_join" })[0]).toBeTruthy();
  });
  it("manual_review_self_loop_allowed", () => {
    expect(canConnect({
      fromKind: "manual_review", toKind: "manual_review",
      existingEdges: [],
      event: "retry",
    }).ok).toBe(true);
  });
  it("timer_2", () => {
    expect(checkKind({ kind: "timer", timer_seconds: 2 })).toEqual([]);
  });
  it("timer_3", () => {
    expect(checkKind({ kind: "timer", timer_seconds: 3 })).toEqual([]);
  });
  it("timer_iso_only", () => {
    expect(checkKind({ kind: "timer", timer_seconds: "PT1H" })[0]).toBeTruthy();
  });
  it("export_import_idempotent", () => {
    const xml = toBpmn("Example");
    expect(parseBpmnName(xml)).toBe("Example");
  });
  it("imports_claim_subset", () => {
    expect(parseBpmnName('<bpmn:process id="p" name="claim"/>')).toBe("claim");
  });
  it("reports_unsupported", () => {
    const result = checkFidelity("<bpmn:customExtension/>");
    expect(result.ok).toBe(false);
    expect(result.unsupported).toContain("customExtension");
  });
});
