/** Report summary and saved views (U35). */

import { useEffect, useState, type JSX } from "react";

export interface ReportSummary {
  buckets: number;
  breaches: number;
  cycle_time_seconds: number;
  forecast: number;
  anomaly: boolean;
}

export function Reports({ fetchImpl = fetch }: { fetchImpl?: typeof fetch }): JSX.Element {
  const [summary, setSummary] = useState<ReportSummary | null>(null);
  const [views, setViews] = useState<string[]>([]);
  useEffect(() => {
    void fetchImpl("/reports/summary").then((response) => response.json()).then(setSummary);
    void fetchImpl("/reports/views").then((response) => response.json()).then((body) => {
      setViews((body.items ?? []).map((item: { name: string }) => item.name));
    });
  }, [fetchImpl]);
  return (
    <section aria-label="Reports">
      <h2>Reports</h2>
      <p role="status">{summary ? `${summary.buckets} buckets, ${summary.breaches} breaches` : "Loading"}</p>
      {summary?.anomaly ? <p role="alert">Volume anomaly detected</p> : null}
      <ul>{views.map((name) => <li key={name}>{name}</li>)}</ul>
    </section>
  );
}
