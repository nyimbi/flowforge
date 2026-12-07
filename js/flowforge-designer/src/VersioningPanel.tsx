/** Definition version lifecycle assembled from existing primitives (U34). */

import { useState, type JSX } from "react";

export interface DefinitionVersion {
  version: string;
  status: "draft" | "review" | "published";
  createdAt: string;
}

export interface VersioningApi {
  versions(): Promise<DefinitionVersion[]>;
  branch(from: string): Promise<void>;
  diff(left: string, right: string): Promise<{ added: string[]; removed: string[]; changed: string[] }>;
  promote(from: string): Promise<void>;
  tag(version: string, tag: string): Promise<void>;
  pin(version: string, policy: "auto_upgrade" | "stay_on_version"): Promise<void>;
}

export interface VersioningPanelProps {
  api: VersioningApi;
  onError?: (message: string) => void;
}

export function VersioningPanel({ api, onError }: VersioningPanelProps): JSX.Element {
  const [versions, setVersions] = useState<DefinitionVersion[]>([]);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [diff, setDiff] = useState<{ added: string[]; removed: string[]; changed: string[] } | null>(null);
  const [error, setError] = useState("");
  if (versions.length === 0 && !error) void api.versions().then(setVersions);

  const run = async (action: () => Promise<void>) => {
    try {
      await action();
      setError("");
      setVersions(await api.versions());
    } catch (cause) {
      setError(String(cause));
      onError?.(String(cause));
    }
  };

  return (
    <section aria-label="Definition versions">
      <h2>Versions</h2>
      {error ? <p role="alert">{error}</p> : null}
      <ul>
        {versions.map((version) => (
          <li key={version.version}>
            <span>{version.version}</span>
            <span>{version.status}</span>
            <button type="button" onClick={() => void run(() => api.branch(version.version))}>
              Branch
            </button>
            <button type="button" onClick={() => setLeft(version.version)}>Diff left</button>
            <button type="button" onClick={() => setRight(version.version)}>Diff right</button>
            <button type="button" onClick={() => void run(() => api.promote(version.version))}>
              Promote
            </button>
            <button type="button" onClick={() => void run(() => api.tag(version.version, "stable"))}>
              Tag stable
            </button>
            <button type="button" onClick={() => void run(
              () => api.pin(version.version, "stay_on_version"),
            )}>Pin</button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => void run(async () => {
          if (!left || !right) throw new Error("select two versions");
          setDiff(await api.diff(left, right));
        })}
      >
        Show diff
      </button>
      {diff ? (
        <div>
          <p>Added: {diff.added.join(", ") || "none"}</p>
          <p>Removed: {diff.removed.join(", ") || "none"}</p>
          <p>Changed: {diff.changed.join(", ") || "none"}</p>
        </div>
      ) : null}
    </section>
  );
}
