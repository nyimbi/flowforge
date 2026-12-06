import { describe, it, expect } from "vitest";
import { parseIsoDuration, formatSeconds, DurationError, toEngine, fromEngine } from "../src/dslAdapter";

describe("dslAdapter", () => {
  it("parses_iso_duration_forms", () => {
    expect(parseIsoDuration("PT24H")).toBe(86400);
    expect(parseIsoDuration("P1DT2H")).toBe(93600);
    expect(parseIsoDuration("PT0S")).toBe(0);
    expect(parseIsoDuration("PT30M")).toBe(1800);
    expect(parseIsoDuration("P1D")).toBe(86400);
  });
  it("rejects_unsupported_duration", () => {
    expect(() => parseIsoDuration("PT1.5H")).toThrow(DurationError);
    expect(() => parseIsoDuration("P1W")).toThrow(DurationError);
    expect(() => parseIsoDuration("T1H")).toThrow(DurationError);
    expect(() => parseIsoDuration("")).toThrow(DurationError);
  });
  it("formatSeconds", () => {
    expect(formatSeconds(86400)).toBe("PT86400S");
  });
  it("preserves_unknown_fields", () => {
    const eng: any = { key: "k", version: "1", subject_kind: "s", initial_state: "a", states: [{ name: "a", kind: "manual_review", foo: 42 }], transitions: [] };
    const d = fromEngine(eng);
    const back = toEngine(d);
    expect((back.states[0] as any).extensions?.foo ?? (back.states[0] as any).foo).toBe(42);
  });
  it("from_to_renamed", () => {
    const eng: any = { key: "k", version: "1", subject_kind: "s", initial_state: "a", states: [{ name: "a", kind: "manual_review" }], transitions: [{ id: "t1", event: "go", from_state: "a", to_state: "a" }] };
    const d = fromEngine(eng);
    expect(d.transitions[0].from).toBe("a");
    expect(d.transitions[0].to).toBe("a");
  });
});

it("dsl_adapter_idempotent", () => {
  const canonical = (value: unknown): string => JSON.stringify(value, Object.keys(value as object).sort());
  const eng: any = {
    key: "k", version: "1", subject_kind: "s", initial_state: "a",
    states: [{ name: "a", kind: "manual_review" }, { name: "b", kind: "terminal_success" }],
    transitions: [{ id: "t1", event: "go", from_state: "a", to_state: "b" }],
  };
  const once = toEngine(fromEngine(eng));
  const twice = toEngine(fromEngine(once));
  expect(canonical(twice)).toBe(canonical(once));
});

it("escalation_round_trip", () => {
  const designer: any = {
    id: "k", name: "s", version: "1", initial_state: "a", terminal_states: ["b"],
    states: [{ id: "a", name: "a", kind: "manual_review", escalation: { after: "PT60S", to: "reviewer", notify: ["x"] } }],
    transitions: [],
  };
  const engine = toEngine(designer);
  expect((engine as any).escalations?.[0]?.trigger?.state).toBe("a");
  expect((engine as any).escalations?.[0]?.trigger?.kind).toBe("sla_breach");
  const back: any = fromEngine(engine);
  expect(back.states[0].escalation).toBeDefined();
});
