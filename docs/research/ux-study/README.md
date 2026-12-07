# UX study protocol (U16)

Status: instrumented, study not yet run. No SUS score is claimed for
FlowForge until a real study with consenting participants is completed.

## Instrumentation

- `POST /research/sus` accepts ten 1-5 answers, a surface name and an
  explicit consent flag. Consent false returns 403 and stores nothing.
- Scores use Brooke's alternating offsets multiplied by 2.5; grade bands
  follow Lewis and Sauro (A 80.8+, B 74.1+, C 65.0+, D 51.7+, F below).
- `GET /research/report?surface=&days=` returns response counts and mean
  scores. It never returns raw answers or user identifiers.
- The ops console ships a ten-item survey component with a consent checkbox
  and a disabled Submit button until all ten answers and consent are present.

## Study procedure

1. Recruit at least 10 participants who have not seen the current UI.
2. Give each participant the same three task scripts: generate a JTBD
   bundle, find a stuck instance, and complete a human task on mobile.
3. After each task, present the SUS survey for that surface.
4. Collect funnel and heatmap data only from participants who consented.
5. Compute per-surface mean, median and confidence interval; record the
   signed CSV and generated report under `docs/research/ux-study/`.
6. Mark the study complete in `docs/audit/ux-excellence.md` with date and
   participant count.

Sources: [SUS](../../research/scaffolded-capabilities/sources/sus-scale.md),
[WCAG 2.2](../../research/scaffolded-capabilities/sources/wcag-22.md).

## BLOCKED_ON

Consenting participants and a signed study artifact. The code path is fully
tested; the research result is not fabricated.
