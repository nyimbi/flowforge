# @flowforge/runtime-client changelog

## Unreleased

- Added typed WebSocket event envelopes for `instance.created` and
  `instance.state_changed`, including exported type guards and runtime
  validation for reserved event names before dispatch.

## 0.1.0 (2026-05-06)

Initial release (U16).

### Added

- `FlowforgeClient` — typed REST client: `listDefs`, `getDef`, `validateDef`, `getCatalog`, `startInstance`, `sendEvent`, `getInstance`
- `FlowforgeWsClient` — WebSocket subscription with exponential-backoff reconnect and `WebSocketImpl` injection
- `useFlowforgeWorkflow` — React hook combining REST + WS for a single instance (React injected, no direct peer dep)
- `useTenantQueryKey` — host-pluggable React Query key builder
- `buildTenantQueryKey` — pure key builder utility
- Cookie auth (`credentials: "include"`) + double-submit-cookie CSRF (`X-CSRF-Token`)
- Idempotency-Key header on all writes
- Retry/backoff on network errors and 5xx responses
- OpenAPI-generated Zod schemas for all API response shapes
- Vitest tests covering REST, WS, retry, CSRF, idempotency, and hook utilities
