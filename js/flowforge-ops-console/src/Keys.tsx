/** Signing key management surface (U36). */

import { useEffect, useState, type JSX } from "react";

export interface SigningKey {
  key_id: string;
  status: string;
  age_days: number;
}

export function Keys({ fetchImpl = fetch }: { fetchImpl?: typeof fetch }): JSX.Element {
  const [keys, setKeys] = useState<SigningKey[]>([]);
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const refresh = () => void fetchImpl("/keys").then((response) => response.json())
    .then((body) => setKeys(body.items ?? []));
  useEffect(refresh, [fetchImpl]);

  const act = async (action: "rotate" | "revoke", keyId: string) => {
    const response = await fetchImpl(`/keys/${keyId}/${action}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ confirmation }),
    });
    if (!response.ok) {
      setError(`Action ${action} rejected`);
      return;
    }
    setError("");
    setConfirmation("");
    refresh();
  };

  return (
    <section aria-label="Signing keys">
      <h2>Signing keys</h2>
      {error ? <p role="alert">{error}</p> : null}
      <ul>
        {keys.map((key) => (
          <li key={key.key_id}>
            <span>{key.key_id}</span>
            <span>{key.status}</span>
            <span>{key.age_days} days</span>
            <button type="button" onClick={() => void act("rotate", key.key_id)}>Rotate</button>
            <button type="button" onClick={() => void act("revoke", key.key_id)}>Revoke</button>
          </li>
        ))}
      </ul>
      <label>
        Confirm key id
        <input value={confirmation} onChange={(event) => setConfirmation(event.target.value)} />
      </label>
    </section>
  );
}
