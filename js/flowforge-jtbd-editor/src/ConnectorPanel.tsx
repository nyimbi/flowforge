/** Marketplace panel for the JTBD editor (U33). */

import { useState, type JSX } from "react";

export interface ConnectorManifestView {
  id: string;
  name: string;
  category: string;
  capabilities: string[];
  credentials: string[];
  health: string;
  enabled: boolean;
}

export interface ConnectorApi {
  list(): Promise<ConnectorManifestView[]>;
  enable(id: string, credentialsRef: string | null): Promise<void>;
  disable(id: string): Promise<void>;
  health(id: string): Promise<string>;
}

export interface ConnectorPanelProps {
  api: ConnectorApi;
  onError?: (message: string) => void;
}

export function ConnectorPanel({ api, onError }: ConnectorPanelProps): JSX.Element {
  const [items, setItems] = useState<ConnectorManifestView[]>([]);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [refs, setRefs] = useState<Record<string, string>>({});

  const refresh = async () => setItems(await api.list());
  if (items.length === 0 && !error) void refresh();

  const fail = (message: string) => {
    setError(message);
    onError?.(message);
  };

  return (
    <aside aria-label="Connectors">
      <h3>Connectors</h3>
      <input
        type="search"
        aria-label="Filter connectors"
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
      />
      {error ? <p role="alert">{error}</p> : null}
      <ul>
        {items
          .filter((item) => item.name.toLowerCase().includes(filter.toLowerCase()))
          .map((item) => (
            <li key={item.id}>
              <strong>{item.name}</strong>
              <span>{item.category}</span>
              <span>{item.capabilities.join(", ")}</span>
              {item.credentials.length > 0 ? (
                <input
                  aria-label={`${item.name} credentials reference`}
                  value={refs[item.id] ?? ""}
                  onChange={(event) => setRefs((prev) => ({ ...prev, [item.id]: event.target.value }))}
                />
              ) : null}
              <button
                type="button"
                onClick={async () => {
                  try {
                    if (item.enabled) await api.disable(item.id);
                    else await api.enable(item.id, refs[item.id] || null);
                    setError("");
                    await refresh();
                  } catch (cause) {
                    fail(String(cause));
                  }
                }}
              >
                {item.enabled ? "Disable" : "Enable"}
              </button>
              <button
                type="button"
                onClick={async () => {
                  try {
                    const status = await api.health(item.id);
                    setError("");
                    await refresh();
                    if (status === "failed") fail("health check failed");
                  } catch (cause) {
                    fail(String(cause));
                  }
                }}
              >
                Check health
              </button>
            </li>
          ))}
      </ul>
    </aside>
  );
}
