/** Threshold alert rule editor (U35). */

import { useState, type JSX } from "react";

export function Alerts({ check }: {
  check?: (rule: { metric: string; threshold: number }) => Promise<{ fired: boolean }>;
}): JSX.Element {
  const [threshold, setThreshold] = useState(5);
  const [fired, setFired] = useState<boolean | null>(null);
  return (
    <section aria-label="Alerts">
      <h2>Alerts</h2>
      <label>
        Breach threshold
        <input
          type="number"
          value={threshold}
          onChange={(event) => setThreshold(Number(event.target.value))}
        />
      </label>
      <button
        type="button"
        onClick={() => void check?.({ metric: "breach_count", threshold }).then(
          (result) => setFired(result.fired),
        )}
      >
        Check now
      </button>
      <p role="status">{fired === null ? "Not checked" : fired ? "Alert would fire" : "Within threshold"}</p>
    </section>
  );
}
