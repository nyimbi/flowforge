# flowforge-connectors

Connector SDK and starter connector implementations for Flowforge workflow hosts.

This package is part of the Flowforge shipping package set at `0.5.0`. Connector
conformance tests cover payload validation, timeout handling, lifecycle cleanup,
and fail-closed webhook verification inside the PyPI release gate.

## Included Connectors

- `HTTPWebhookConnector`
- `SlackConnector`
- `SMTPConnector`
- `TwilioSMSConnector`
- `StripeWebhookVerifier`
- `GitHubWebhookVerifier`
- `HubSpotConnector`
- `PostgresQueryConnector`
- `RedisConnector`
- `S3Connector`
- `KafkaTrigger`
- `SQSTrigger`

All connectors subclass `ConnectorBase` and return `ConnectorResult` instead of
raising operational failures.
Connectors can be used as async context managers; `ConnectorBase.__aexit__`
calls `close()`, and stateful connectors override `close()` to release clients.

Each connector also exposes a `payload_models` catalog keyed by operation name.
Models are frozen dataclasses with `from_payload(...)` and `to_payload()` helpers,
so hosts can validate payload shape before dispatch while legacy `dict` payloads
continue to work.

## Minimal Usage

```python
from flowforge_connectors import HTTPWebhookConnector, SlackConnector, SlackMessagePayload
from flowforge_connectors import HTTPRequestPolicy, HTTPRetryPolicy

policy = HTTPRequestPolicy(
    retry=HTTPRetryPolicy(max_attempts=3, backoff_seconds=0.25),
)
connector = HTTPWebhookConnector("https://example.com/hook", policy=policy)
result = await connector.execute({"event": "workflow.completed"})

if not result.ok:
    # Persist or route result.error through the host's retry policy.
    ...

slack = SlackConnector("https://hooks.slack.com/services/T000/B000/xxxx")
payload = SlackMessagePayload(text="workflow completed")
result = await slack.execute(payload)

async with slack:
    await slack.execute(payload)
```

Webhook verifiers implement `verify_webhook(body, headers)` and return a boolean
signature verdict. The base connector fails closed by default; unsigned inbound
input must be explicit via `allow_unsigned_webhooks=True` or an override.

## HTTP Policy Hooks

HTTP-based connectors (`HTTPWebhookConnector`, `SlackConnector`,
`TwilioSMSConnector`, `HubSpotConnector`, and presigned S3 uploads) accept an
optional `HTTPRequestPolicy`. Defaults preserve the original single-attempt
behavior. Hosts can opt into retryable status codes, exponential backoff,
minimum-interval rate limiting, a custom async sleep function for tests, and an
`on_retry(connector_id, attempt, delay, reason)` observability hook.

## Development

```bash
uv run pytest python/flowforge-connectors/tests
```
