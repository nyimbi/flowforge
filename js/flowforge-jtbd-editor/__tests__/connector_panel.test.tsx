import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ConnectorPanel, type ConnectorApi, type ConnectorManifestView } from "../src/ConnectorPanel";

afterEach(cleanup);

function api(overrides: Partial<ConnectorApi> = {}): ConnectorApi {
  let items: ConnectorManifestView[] = [{
    id: "kafka", name: "Kafka", category: "event_bus",
    capabilities: ["trigger"], credentials: ["bootstrap_servers"],
    health: "unconfigured", enabled: false,
  }];
  return {
    list: async () => items,
    enable: async (id, ref) => {
      if (!ref) throw new Error("credentials required");
      items = items.map((item) => item.id === id ? { ...item, enabled: true } : item);
    },
    disable: async (id) => {
      items = items.map((item) => item.id === id ? { ...item, enabled: false } : item);
    },
    health: async () => "ok",
    ...overrides,
  };
}

it("lists, filters and enables connectors", async () => {
  render(<ConnectorPanel api={api()} />);
  await waitFor(() => expect(screen.getByText("Kafka")).toBeTruthy());
  fireEvent.change(screen.getByLabelText("Filter connectors"), { target: { value: "nope" } });
  expect(screen.queryByText("Kafka")).toBeNull();
  fireEvent.change(screen.getByLabelText("Filter connectors"), { target: { value: "" } });

  fireEvent.click(screen.getByRole("button", { name: "Enable" }));
  await waitFor(() => expect(screen.getByText(/credentials required/)).toBeTruthy());
  fireEvent.change(screen.getByLabelText("Kafka credentials reference"), {
    target: { value: "secret-ref" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Enable" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Disable" })).toBeTruthy());
  fireEvent.click(screen.getByRole("button", { name: "Check health" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("reports health failures", async () => {
  const onError = vi.fn();
  render(<ConnectorPanel api={api({ health: async () => "failed" })} onError={onError} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "Check health" })).toBeTruthy());
  fireEvent.click(screen.getByRole("button", { name: "Check health" }));
  await waitFor(() => expect(onError).toHaveBeenCalledWith("health check failed"));
});
