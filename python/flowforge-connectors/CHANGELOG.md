# Changelog

## Unreleased

- Added typed payload dataclasses per connector operation. Connectors expose
  `payload_models` while preserving legacy dict payload compatibility.
- Added injectable HTTP retry/backoff/rate-limit policy hooks for HTTP-based
  connectors. Defaults preserve single-attempt behavior.
- Added async context-manager lifecycle support on `ConnectorBase`; stateful
  connectors release held clients from `close()` on context exit.

## 0.1.0

- Added the incubating connector SDK with `ConnectorBase` and `ConnectorResult`.
- Added starter outbound connectors for HTTP webhooks, Slack, SMTP, Twilio,
  HubSpot, Postgres, Redis, and S3.
- Added inbound/trigger helpers for Stripe webhooks, GitHub webhooks, Kafka, and
  SQS.
- Added unit tests for construction validation, optional dependency fallbacks,
  webhook verification failures, and trigger polling behavior.
