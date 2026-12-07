# Integration capabilities (P3)

## Event buses and documents

Kafka (`KafkaTrigger`) and SQS (`SQSTrigger`) connectors already ship in
`flowforge-connectors`. `OcrConnector` closes the document gap: it accepts
`text`, base64 `image_b64`, or `file_path`, and uses an injected
`bytes -> str` extractor or lazily imported Pillow/pytesseract. Failures
are returned as `ConnectorResult(ok=False, error=...)`.

## iPaaS catalog and RPA

`ConnectorRegistry` exposes immutable `ConnectorManifest` records for
built-in connectors, searchable by category and capability. Hosts choose
what to enable per tenant; the catalog itself never grants access.

`RpaConnector` replays an allow-listed script of `click`, `fill`, `press`
and `capture` actions against a host-supplied `RpaDriver`. Unknown actions
and missing arguments are refused rather than dispatched dynamically.

## External IdP federation

`flowforge_fastapi.federation` implements OIDC discovery, JWKS retrieval
and RS256 ID-token verification using `cryptography`, with no auth SDK:

- `discover()` validates that the discovery document's `issuer` matches
  configuration.
- `verify_id_token()` checks signature, `iss`, `aud`, `sub`, `exp`, `iat`
  and `nbf` with a configurable leeway.
- `FederatedPrincipalExtractor` is a drop-in `PrincipalExtractor`: it
  reads the bearer header, verifies the token, and maps claims to a
  `Principal` (including roles). JWKS are cached after first use.

Tests run a real RSA-signed token against a local JWKS document; no live
IdP or credentials are required. SAML is not included: OIDC is the
supported federation path.

## Agentic MCP tool calling

`flowforge_ai.mcp` provides `StdioMcpTransport` (JSON-RPC 2.0 over
newline-delimited stdio, the MCP stdio binding) and `McpToolClient`,
which discovers tools, validates arguments against their declared JSON
schema, invokes them, and emits provider-ready function specifications.
The integration test launches a real MCP server subprocess.

## Completed integration gaps

- OCR now declares an `ocr` extra (Pillow, pytesseract) and validates image
  magic bytes before OCR.
- RPA ships `PlaywrightRpaDriver` behind the `rpa` extra; the connector
  remains driver-agnostic.
- The connector catalog loads validated remote manifests, refuses duplicate
  ids, and stores per-tenant enablement in `workflow_connector_enablement`.
  FastAPI exposes `/connectors` with list, get, enable, disable and health.
- Product telemetry is wired into OTel through `install_telemetry()` and an
  authenticated `/telemetry/events` endpoint. Only allow-listed scalar
  properties and salted session hashes leave the client.
- The MCP client handles `tools/list` pagination, `list_changed`
  notifications, a confirmation callback, HTTP/SSE transport, resources and
  prompts. Tool schemas accept the standard `inputSchema` field.

## SAML federation

`flowforge-saml` verifies signed SAML 2.0 assertions with `signxml`, checks
issuer, audience, time conditions and `InResponseTo` replay, maps NameID and
`roles` attributes to a `Principal`, and provides `SamlPrincipalExtractor`
for FastAPI hosts. Tests sign a real assertion with a locally generated RSA
certificate; no live IdP is required for verification.

Production federation still needs a tenant IdP entity id, SSO URL, signing
certificate and audience, which are host configuration, not repository data.

## SAML HTTP surface

`flowforge_saml.build_saml_router(config, acs_url)` mounts
`GET /saml/metadata` and `POST /saml/acs`. The latter verifies the
POST-bound assertion, checks issuer/audience/time/replay, and returns the
mapped principal. `config_from_env()` reads host configuration from
`FF_SAML_ISSUER`, `FF_SAML_IDP_ENTITY_ID`, `FF_SAML_IDP_SSO_URL`,
`FF_SAML_AUDIENCE`, and either `FF_SAML_CERTIFICATE_PEM` or
`FF_SAML_CERTIFICATE_PATH`. A real IdP configuration is still supplied by
the host.

## Shared mobile queue

`js/flowforge-mobile/src/queue.ts` is the framework-agnostic action queue
used by both the PWA and the Expo native client. It accepts any
`StorageLike` implementation (browser `localStorage` or `AsyncStorage`).
