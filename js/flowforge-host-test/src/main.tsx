import { useMemo, useState, type JSX } from "react";
import { createRoot } from "react-dom/client";

import {
  Designer,
  createDesignerStore,
  sampleForm,
  sampleWorkflow,
  type RolePermissions,
  type WorkflowDef,
} from "@flowforge/designer";

/**
 * A host application integrates the designer through its public API only: it owns
 * the workflow's storage, decides the signed-in role, and enforces that role itself
 * on save. The designer shapes the UI; it does not persist or authorise anything.
 */

const STORAGE_KEY = "flowforge-host-test:workflow";

const ROLES: RolePermissions = {
  viewer: { edit: false, manageVersions: false, simulate: true },
  editor: { edit: true, manageVersions: false, simulate: true },
  admin: { edit: true, manageVersions: true, simulate: true },
};

const loadWorkflow = (): WorkflowDef => {
  const saved = window.localStorage.getItem(STORAGE_KEY);
  return saved ? (JSON.parse(saved) as WorkflowDef) : sampleWorkflow();
};

const App = (): JSX.Element => {
  const [role, setRole] = useState<keyof typeof ROLES>("editor");
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:8000");
  const [status, setStatus] = useState("");
  const store = useMemo(
    () => createDesignerStore({ workflow: loadWorkflow(), form: sampleForm() }),
    [],
  );

  // The host enforces the role on save. Hiding the designer's controls is not a
  // security boundary; this check is.
  const canSave = ROLES[role].edit === true;
  const save = (): void => {
    if (!canSave) {
      setStatus(`Not saved: the ${role} role cannot change workflows.`);
      return;
    }
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(store.getState().workflow));
    setStatus(`Saved at ${new Date().toLocaleTimeString()}.`);
  };

  return (
    <section aria-label="Host controls" style={{ display: "grid", gap: 8 }}>
      <div style={{ display: "flex", gap: 12, alignItems: "center", padding: "0 12px", flexWrap: "wrap" }}>
        <label>
          Role{" "}
          <select value={role} onChange={(e) => setRole(e.target.value as keyof typeof ROLES)}>
            {Object.keys(ROLES).map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Runtime API{" "}
          <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} size={28} />
        </label>
        <button type="button" onClick={save} disabled={!canSave}>
          Save workflow
        </button>
        <span role="status">{status}</span>
      </div>
      <Designer
        store={store}
        role={role}
        roles={ROLES}
        runtime={{ baseUrl, workflowKey: "claim" }}
      />
    </section>
  );
};

createRoot(document.getElementById("root") as HTMLElement).render(<App />);
