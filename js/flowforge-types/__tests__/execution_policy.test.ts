import { describe, expect, it } from "vitest";

import { resolveExecutionPolicy } from "../src/execution_policy.js";

describe("resolveExecutionPolicy", () => {
  it("returns undefined when neither side sets a policy", () => {
    expect(resolveExecutionPolicy(undefined, undefined)).toBeUndefined();
  });

  it("carries the workflow policy when the effect has no retry", () => {
    expect(resolveExecutionPolicy({ max_attempts: 2, backoff_seconds: 7 }, undefined)).toEqual({
      max_attempts: 2,
      backoff_seconds: 7,
    });
  });

  it("lets effect retry override only the fields it sets", () => {
    expect(
      resolveExecutionPolicy(
        { max_attempts: 2, backoff_seconds: 7, timeout_seconds: 9 },
        { max_attempts: 5 },
      ),
    ).toEqual({ max_attempts: 5, backoff_seconds: 7, timeout_seconds: 9 });
  });

  it("reads effect retry alone when the workflow sets nothing", () => {
    expect(resolveExecutionPolicy(undefined, { max_attempts: 4, backoff_seconds: 15 })).toEqual({
      max_attempts: 4,
      backoff_seconds: 15,
    });
  });
});
