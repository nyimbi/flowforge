# Process intelligence (P2)

FlowForge mines its own append-only event log; no external BI system is
required. The API is mounted with
`build_intelligence_router(session_factory=..., ...)` at `/intelligence`.

## Mining

- `case_traces` groups `workflow_events` by instance and orders by
  `(occurred_at, seq)`.
- `discover_variants` ranks traces by case count, tie-broken
  lexicographically; `directly_follows` emits edge counts for the DFG.
- `conformance_gaps` reports variants absent from an allowed-path
  catalogue (a declared process model).
- `load_case_events` reads from `workflow_events` joined to
  `workflow_instances`, tenant-scoped, with optional time bounds.

`POST /intelligence/variants` returns both variants and the DFG;
`POST /intelligence/conformance` returns deviations from allowed paths.

## Custom KPI builder

`KpiSpec` selects one of five whitelisted rollup metrics (`entered`,
`exited`, `dwell`, `breach`, `failure`), a group-by (`state` or `def_key`),
an aggregate (`sum`/`avg`), an optional definition filter, and a 1-720 h
window. `kpi_statement` composes identifiers from frozen mappings and binds
all values; user input never reaches SQL text. `POST /intelligence/kpi`
returns named series from `workflow_metrics_rollup`.

## Prediction

`predict_remaining_seconds` matches a running case's prefix against
historical completed traces and returns the median remaining duration,
falling back to `default_seconds` when the prefix is unknown.
`risk_score` combines deviant-activity hits and SLA breaches into a 0-1
score. `POST /intelligence/predict` derives histories from stored cases.

These are deterministic, auditable estimates, not trained models: the
same event log always yields the same answer, which matters for a system
whose decisions must be replayable.

## Trained remaining-time model

`flowforge_sqlalchemy.predictive` trains a case-level ElasticNet model on
`log1p(remaining_seconds)` with a deterministic 80/20 split and fixed random
state. Artifacts are `model.joblib` plus a metadata JSON with feature order,
vocabulary, MAE and a sha256. Inference calls `predict_remaining_time(...)`,
returns seconds, model version, fallback flag and a drift flag, and falls
back to the deterministic median heuristic when no artifact exists.

PM4Py is the algorithmic precedent for case-level splitting, but it is
AGPLv3 and is not a dependency of this Apache-2.0 package. scikit-learn
provides the BSD-licensed ElasticNet implementation.

Train with `train_model(events, out_dir=<dir>, version="v1")`. The model is
never trained at request time, so replay stays deterministic.
