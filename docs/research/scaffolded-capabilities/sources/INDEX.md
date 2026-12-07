# Source index

Research pass: 2026-12-07. Protocol: one file per source under this directory;
each file records title, URL, fetch date, and the exact claims it supports.
Claims without an archived row are marked `unverified` in the plan.

| File | Title | URL | Fetched | Supports |
|---|---|---|---|---|
| mcp-tools.md | MCP 2025-11-25 Tools | https://modelcontextprotocol.org/specification/2025-11-25/server/tools | 2026-12-07 | `tools/list` pagination, `inputSchema`, human-in-the-loop guidance, tool result error handling |
| bpmn-2.0.md | BPMN 2.0 specification | https://www.omg.org/spec/BPMN/2.0/PDF | 2026-12-07 | BPMN 2.0 covers collaboration, process and choreography diagrams; standardises business process notation |
| yjs-crdt.md | Yjs CRDT docs and internals | https://docs.yjs.dev/ , https://github.com/yjs/yjs/blob/main/INTERNALS.md | 2026-12-07 | Shared types merge concurrent edits without conflicts; YATA algorithm; state-vector sync is the SOTA approach for collaborative editors |
| wcag-22.md | WCAG 2.2 | https://w3.org/TR/wcag22 | 2026-12-07 | WCAG 2.2 is the current W3C accessibility recommendation; manual screen-reader validation is required alongside automated checks |
| sus-scale.md | System usability scale | https://en.wikipedia.org/wiki/System_usability_scale , https://media.springernature.com/original/springer-static/esm/art%3A10.1186%2Fs12909-026-08648-3/MediaObjects/12909_2026_8648_MOESM7_ESM.pdf | 2026-12-07 | Ten-item SUS, Brooke 1996 scoring, Lewis & Sauro curved grade bands |
| pm4py.md | PM4Py process mining | https://processintelligence.solutions/pm4py/api/api/pm4py.ml.html , http://pm4py.pads.rwth-aachen.de/prediction-of-remaining-time | 2026-12-07 | Train/test split for event logs; remaining-time prediction is a recognised process-mining task; ElasticNet/RNN baselines |
| postgres-rls.md | PostgreSQL row security policies | https://www.postgresql.org/docs/current/ddl-rowsecurity.html | 2026-12-07 | RLS policies constrain rows per role before user conditions; tenant GUC pattern requires connection-local setting |
| temporal-durable.md | Temporal durable execution | https://docs.temporal.io/workflow-execution/event , https://docs.temporal.io/durable-execution | 2026-12-07 | Event history is the source of truth for recovery; idempotency/outbox/inbox patterns coordinate external side effects |
| expo-submit.md | Expo build and submit | https://docs.expo.dev/build/introduction/ , https://docs.expo.dev/deploy/submit-to-app-stores/ | 2026-12-07 | EAS Build signs binaries; EAS Submit uploads to App Store and Play Store from CI; OTA updates available |
| graphql-http.md | GraphQL serving over HTTP | https://graphql.org/learn/serving-over-http/ | 2026-12-07 | Queries/mutations use stateless HTTP; subscriptions need a separate transport; N+1 avoidance is a documented concern |
| skos.md | SKOS Simple Knowledge Organization System | https://www.w3.org/TR/skos-primer/ | 2026-12-07 | RDF vocabulary for glossary and ontology overlay |
| hnsw.md | HNSW approximate nearest neighbour search | https://arxiv.org/abs/1603.09320v4 | 2026-12-07 | Semantic discovery index algorithm |
