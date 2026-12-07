import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { VersioningPanel, type VersioningApi, type DefinitionVersion } from "../src/VersioningPanel";

afterEach(cleanup);

function makeApi(): VersioningApi {
  let versions: DefinitionVersion[] = [
    { version: "1.0.0", status: "published" as const, createdAt: "2026-01-01" },
    { version: "1.1.0-draft", status: "draft" as const, createdAt: "2026-01-02" },
  ];
  return {
    versions: async () => versions,
    branch: async () => { versions = [...versions, { version: "1.2.0-draft", status: "draft", createdAt: "2026-01-03" }]; },
    diff: async () => ({ added: ["review"], removed: [], changed: ["submit"] }),
    promote: async () => { versions = versions.map((v) => v.version === "1.1.0-draft" ? { ...v, status: "review" } : v); },
    tag: async () => undefined,
    pin: async () => undefined,
  };
}

it("shows versions and diff output", async () => {
  render(<VersioningPanel api={makeApi()} />);
  await waitFor(() => expect(screen.getByText("1.0.0")).toBeTruthy());
  fireEvent.click(screen.getAllByRole("button", { name: "Diff left" })[0]!);
  fireEvent.click(screen.getAllByRole("button", { name: "Diff right" })[1]!);
  fireEvent.click(screen.getByRole("button", { name: "Show diff" }));
  await waitFor(() => expect(screen.getByText(/Added: review/)).toBeTruthy());
});

it("promotes and branches", async () => {
  render(<VersioningPanel api={makeApi()} />);
  await waitFor(() => expect(screen.getByText("draft")).toBeTruthy());
  fireEvent.click(screen.getAllByRole("button", { name: "Promote" })[0]!);
  await waitFor(() => expect(screen.getByText("review")).toBeTruthy());
  fireEvent.click(screen.getAllByRole("button", { name: "Branch" })[0]!);
  await waitFor(() => expect(screen.getByText("1.2.0-draft")).toBeTruthy());
});

it("reports errors", async () => {
  const onError = vi.fn();
  const api = { ...makeApi(), promote: async () => { throw new Error("approval required"); } };
  render(<VersioningPanel api={api} onError={onError} />);
  await waitFor(() => expect(screen.getAllByRole("button", { name: "Promote" })[0]!).toBeTruthy());
  fireEvent.click(screen.getAllByRole("button", { name: "Promote" })[0]!);
  await waitFor(() => expect(onError).toHaveBeenCalled());
});
