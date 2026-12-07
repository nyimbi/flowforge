import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { Keys } from "../src/Keys";

afterEach(cleanup);

it("lists keys and requires typed confirmation", async () => {
  const post = vi.fn(async (_url: string, options?: RequestInit) => ({
    ok: options !== undefined,
  })) as unknown as typeof fetch;
  const fetchImpl = (async (url: string, options?: RequestInit) => {
    if (options) return post(url, options);
    return { json: async () => ({ items: [{ key_id: "k1", status: "active", age_days: 2 }] }) };
  }) as unknown as typeof fetch;

  render(<Keys fetchImpl={fetchImpl} />);
  await waitFor(() => expect(screen.getByText("k1")).toBeTruthy());
  fireEvent.change(screen.getByLabelText("Confirm key id"), { target: { value: "k1" } });
  fireEvent.click(screen.getByRole("button", { name: "Rotate" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(screen.queryByRole("alert")).toBeNull();
});
