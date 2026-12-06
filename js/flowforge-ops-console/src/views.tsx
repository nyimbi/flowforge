/** Accessible ops-console views (M5 U5-8). */

import type { JSX } from "react";

export interface CountStats {
  active_instances: number;
  error_instances: number;
  outbox_backlog: number;
}

export const OverviewView = ({ stats }: { stats: CountStats }): JSX.Element => (
  <section aria-label="Overview">
    <table>
      <caption>Workflow overview</caption>
      <thead><tr><th scope="col">Metric</th><th scope="col">Value</th></tr></thead>
      <tbody>
        <tr><td>Active instances</td><td>{stats.active_instances}</td></tr>
        <tr><td>Failed instances</td><td>{stats.error_instances}</td></tr>
        <tr><td>Outbox backlog</td><td>{stats.outbox_backlog}</td></tr>
      </tbody>
    </table>
  </section>
);

export interface TaskRow { id: string; status: string; state: string }

export const TasksView = ({ tasks }: { tasks: TaskRow[] }): JSX.Element => (
  <section aria-label="Tasks">
    <table>
      <caption>Human tasks</caption>
      <thead><tr><th scope="col">Task</th><th scope="col">Status</th><th scope="col">State</th></tr></thead>
      <tbody>
        {tasks.map((task) => (
          <tr key={task.id}><td>{task.id}</td><td>{task.status}</td><td>{task.state}</td></tr>
        ))}
      </tbody>
    </table>
  </section>
);

export interface InstanceRow { instance_id: string; def_key: string; state: string }

export const InstancesView = ({ items }: { items: InstanceRow[] }): JSX.Element => (
  <section aria-label="Instances">
    <table>
      <caption>Workflow instances</caption>
      <thead><tr><th scope="col">Instance</th><th scope="col">Definition</th><th scope="col">State</th></tr></thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.instance_id}>
            <td>{item.instance_id}</td><td>{item.def_key}</td><td>{item.state}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </section>
);

export interface StuckRow extends InstanceRow { idle_seconds: number; threshold_seconds: number }

export const StuckView = ({ items }: { items: StuckRow[] }): JSX.Element => (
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
        {items.map((item) => (
          <tr key={item.instance_id}>
            <td>{item.instance_id}</td><td>{item.state}</td>
            <td>{item.idle_seconds}</td><td>{item.threshold_seconds}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </section>
);

export const InstanceDetailView = ({ instance }: { instance: InstanceRow }): JSX.Element => (
  <section aria-label="Instance detail">
    <h2>Instance {instance.instance_id}</h2>
    <table>
      <caption>Current state</caption>
      <thead><tr><th scope="col">Definition</th><th scope="col">State</th></tr></thead>
      <tbody><tr><td>{instance.def_key}</td><td>{instance.state}</td></tr></tbody>
    </table>
  </section>
);
