import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { Alerts } from "../src/Alerts";
import { Reports } from "../src/Reports";

afterEach(cleanup);

const fetchImpl = (async (url: string) => ({
  json: async () => url.includes("summary")
    ? { buckets: 4, breaches: 9, cycle_time_seconds: 12, forecast: 3, anomaly: true }
    : { items: [{ name: "Breaches" }] },
})) as unknown as typeof fetch;

it("shows report summary, anomaly and saved views", async () => {
  render(<Reports fetchImpl={fetchImpl} />);
  await waitFor(() => expect(screen.getByText(/4 buckets, 9 breaches/)).toBeTruthy());
  expect(screen.getByText("Volume anomaly detected")).toBeTruthy();
  expect(screen.getByText("Breaches")).toBeTruthy();
});

it("evaluates an alert rule", async () => {
  const check = vi.fn(async () => ({ fired: true }));
  render(<Alerts check={check} />);
  fireEvent.change(screen.getByLabelText("Breach threshold"), { target: { value: "7" } });
  fireEvent.click(screen.getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(screen.getByText("Alert would fire")).toBeTruthy());
  expect(check).toHaveBeenCalledWith({ metric: "breach_count", threshold: 7 });
});
