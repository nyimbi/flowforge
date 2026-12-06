/** Accessible, data-wired ops-console views (M5 U5-8). */

import { useEffect, useState, type JSX } from "react";

export interface CountStats {
  active_instances: number;
  error_instances: number;
  outbox_backlog: number;
  throughput_24h?: number;
  breach_24h?: number;
}

export const OverviewView = ({ stats }: { stats: CountStats }): JSX.Element => {
  const throughput = stats.throughput_24h ?? 0;
  const breaches = stats.breach_24h ?? 0;
  const breachRate = throughput > 0 ? `${((breaches / throughput) * 100).toFixed(1)}%` : "n/a";
  return (
    <section aria-label="Overview">
      <table>
        <caption>Workflow overview, last 24 hours</caption>
        <thead><tr><th scope="col">Metric</th><th scope="col">Value</th></tr></thead>
        <tbody>
          <tr><td>Active instances</td><td>{stats.active_instances}</td></tr>
          <tr><td>Failed instances</td><td>{stats.error_instances}</td></tr>
          <tr><td>Outbox backlog</td><td>{stats.outbox_backlog}</td></tr>
          <tr><td>Throughput</td><td>{throughput}</td></tr>
          <tr><td>Breach rate</td><td>{breachRate}</td></tr>
        </tbody>
      </table>
    </section>
  );
};

export type FetchJson = typeof fetch;

function useJson<T>(fetchImpl: FetchJson, url: string): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    setError(null);
    fetchImpl(url, { headers: { accept: "application/json" } })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json() as Promise<T>;
      })
      .then((body) => { if (active) setData(body); })
      .catch((exc: unknown) => { if (active) setError(String(exc)); });
    return () => { active = false; };
  }, [fetchImpl, url]);
  return { data, error };
}

export interface TaskRow { id: string; status: string; state: string }
export type TaskStatus = "open" | "claimed" | "completed" | "cancelled";
export type TaskScope = "group" | "mine" | "all";

export const TasksView = ({
  fetchImpl = fetch,
  status = "open",
  scope = "group",
}: {
  fetchImpl?: FetchJson;
  status?: TaskStatus;
  scope?: TaskScope;
}): JSX.Element => {
  const [selectedStatus, setStatus] = useState<TaskStatus>(status);
  const [selectedScope, setScope] = useState<TaskScope>(scope);
  const { data, error } = useJson<{ items: TaskRow[] }>(
    fetchImpl,
    `/tasks?status=${selectedStatus}&scope=${selectedScope}`,
  );
  return (
    <section aria-label="Tasks">
      <div style={{ display: "flex", gap: 12 }}>
        <label htmlFor="task-status">Status</label>
        <select id="task-status" value={selectedStatus}
          onChange={(event) => setStatus(event.target.value as TaskStatus)}>
          <option value="open">open</option>
          <option value="claimed">claimed</option>
          <option value="completed">completed</option>
          <option value="cancelled">cancelled</option>
        </select>
        <label htmlFor="task-scope">Scope</label>
        <select id="task-scope" value={selectedScope}
          onChange={(event) => setScope(event.target.value as TaskScope)}>
          <option value="group">group</option>
          <option value="mine">mine</option>
          <option value="all">all</option>
        </select>
      </div>
      <p role="status">{error ?? `${data?.items.length ?? 0} tasks`}</p>
      <table>
        <caption>Human tasks</caption>
        <thead><tr><th scope="col">Task</th><th scope="col">Status</th><th scope="col">State</th></tr></thead>
        <tbody>
          {(data?.items ?? []).map((task) => (
            <tr key={task.id}><td>{task.id}</td><td>{task.status}</td><td>{task.state}</td></tr>
          ))}
        </tbody>
      </table>
    </section>
  );
};

export interface InstanceRow { instance_id: string; def_key: string; state: string }

export const InstancesView = ({ fetchImpl = fetch }: { fetchImpl?: FetchJson }): JSX.Element => {
  const { data } = useJson<{ items: InstanceRow[] }>(fetchImpl, "/ops/instances");
  return (
    <section aria-label="Instances">
      <table>
        <caption>Workflow instances</caption>
        <thead><tr><th scope="col">Instance</th><th scope="col">Definition</th><th scope="col">State</th></tr></thead>
        <tbody>
          {(data?.items ?? []).map((item) => (
            <tr key={item.instance_id}>
              <td>{item.instance_id}</td><td>{item.def_key}</td><td>{item.state}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
};

export interface StuckRow extends InstanceRow {
  idle_seconds: number;
  threshold_seconds: number;
}

export const StuckView = ({ fetchImpl = fetch }: { fetchImpl?: FetchJson }): JSX.Element => {
  const { data } = useJson<{ items: StuckRow[] }>(fetchImpl, "/ops/stuck");
  return (
    <section aria-label="Stuck instances">
      <table>
        <caption>Stuck instances</caption>
        <thead>
          <tr>
            <th scope="col">Instance</th><th scope="col">State</th>
            <th scope="col">Idle (seconds)</th><th scope="col">Threshold (seconds)</th>
          </tr>
        </thead>
        <tbody>
          {(data?.items ?? []).map((item) => (
            <tr key={item.instance_id}>
              <td>{item.instance_id}</td><td>{item.state}</td>
              <td>{item.idle_seconds}</td><td>{item.threshold_seconds}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
};

export const InstanceDetailView = ({
  instance,
  targetStates = [],
  onForceTransition = () => undefined,
}: {
  instance: InstanceRow;
  targetStates?: string[];
  onForceTransition?: (body: { to_state: string; reason: string }) => void;
}): JSX.Element => (
  <section aria-label="Instance detail">
    <h2>Instance {instance.instance_id}</h2>
    <table>
      <caption>Current state</caption>
      <thead><tr><th scope="col">Definition</th><th scope="col">State</th></tr></thead>
      <tbody><tr><td>{instance.def_key}</td><td>{instance.state}</td></tr></tbody>
    </table>
    <ForceTransitionAction targetStates={targetStates} onConfirm={onForceTransition} />
  </section>
);

/** Two-step operator action: the first click only opens the confirm step. */
export const ActionButton = ({
  label,
  onConfirm,
}: {
  label: string;
  onConfirm: () => void;
}): JSX.Element => {
  const [confirming, setConfirming] = useState(false);
  return (
    <section aria-label={`${label} confirmation`}>
      {confirming ? (
        <div>
          <p role="status">Confirm {label}?</p>
          <button type="button" onClick={() => { setConfirming(false); onConfirm(); }}>Confirm</button>
          <button type="button" onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      ) : (
        <button type="button" onClick={() => setConfirming(true)}>{label}</button>
      )}
    </section>
  );
};

/** Force-transition confirm: the target state must be typed, reason >= 10 chars. */
export const ForceTransitionAction = ({
  targetStates,
  onConfirm,
}: {
  targetStates: string[];
  onConfirm: (body: { to_state: string; reason: string }) => void;
}): JSX.Element => {
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const valid = targetStates.includes(target) && reason.length >= 10;
  return (
    <section aria-label="Force transition">
      {open ? (
        <div>
          <label htmlFor="force-target">Target state (type to confirm)</label>
          <input id="force-target" value={target} onChange={(event) => setTarget(event.target.value)} />
          <label htmlFor="force-reason">Reason (at least 10 characters)</label>
          <textarea id="force-reason" value={reason} onChange={(event) => setReason(event.target.value)} />
          <button type="button" disabled={!valid} onClick={() => {
            if (!valid) return;
            onConfirm({ to_state: target, reason });
            setOpen(false);
          }}>Apply force transition</button>
          <button type="button" onClick={() => setOpen(false)}>Cancel</button>
        </div>
      ) : (
        <button type="button" onClick={() => setOpen(true)}>Force transition</button>
      )}
    </section>
  );
};
