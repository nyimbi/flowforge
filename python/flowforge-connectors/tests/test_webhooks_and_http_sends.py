"""Webhook signature verification and HTTP send paths.

Signatures are computed here with stdlib HMAC exactly as the providers do.
HTTP sends go to a real stdlib server bound to a loopback port, so the
connector's httpx client, status handling, and error mapping all run for real.
"""

from __future__ import annotations

import hashlib
import hmac
import socket
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from flowforge_connectors.github import GitHubWebhookVerifier
from flowforge_connectors.http import HTTPWebhookConnector
from flowforge_connectors.slack import SlackConnector
from flowforge_connectors.stripe import StripeWebhookVerifier

_BODY = b'{"event":"ping"}'


class _Handler(BaseHTTPRequestHandler):
	def do_POST(self) -> None:  # noqa: N802 - stdlib naming
		length = int(self.headers.get("Content-Length", "0"))
		self.rfile.read(length)
		if self.path == "/json":
			self._reply(200, b'{"accepted":true}', "application/json")
		elif self.path == "/text":
			self._reply(200, b"plain ok", "text/plain")
		elif self.path == "/rejected":
			self._reply(500, b"downstream exploded", "text/plain")
		else:
			self._reply(404, b"no route", "text/plain")

	def _reply(self, status: int, body: bytes, content_type: str) -> None:
		self.send_response(status)
		self.send_header("Content-Type", content_type)
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def log_message(self, format: str, *args: object) -> None:
		return


@pytest.fixture()
def base_url() -> Iterator[str]:
	server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
	thread = threading.Thread(target=server.serve_forever, daemon=True)
	thread.start()
	try:
		yield f"http://127.0.0.1:{server.server_address[1]}"
	finally:
		server.shutdown()
		server.server_close()


def _closed_port_url() -> str:
	with socket.socket() as probe:
		probe.bind(("127.0.0.1", 0))
		port = probe.getsockname()[1]
	return f"http://127.0.0.1:{port}/unreachable"


# ---------------------------------------------------------------- stripe


def _stripe_header(secret: str, body: bytes, timestamp: int) -> str:
	signed = f"{timestamp}.".encode() + body
	digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
	return f"t={timestamp},v1={digest}"


async def test_stripe_accepts_a_correctly_signed_recent_event() -> None:
	verifier = StripeWebhookVerifier("whsec_test")
	header = _stripe_header("whsec_test", _BODY, int(time.time()))
	assert await verifier.verify_webhook(_BODY, {"Stripe-Signature": header}) is True


async def test_stripe_accepts_a_lowercase_signature_header() -> None:
	verifier = StripeWebhookVerifier("whsec_test")
	header = _stripe_header("whsec_test", _BODY, int(time.time()))
	assert await verifier.verify_webhook(_BODY, {"stripe-signature": header}) is True


@pytest.mark.parametrize(
	"header",
	[
		"",
		"v1=abc",
		"t=1700000000",
		"t=notanumber,v1=abc",
	],
)
async def test_stripe_rejects_malformed_signature_headers(header: str) -> None:
	verifier = StripeWebhookVerifier("whsec_test")
	assert await verifier.verify_webhook(_BODY, {"Stripe-Signature": header}) is False


async def test_stripe_rejects_a_timestamp_outside_tolerance() -> None:
	verifier = StripeWebhookVerifier("whsec_test")
	stale = int(time.time()) - 10_000
	header = _stripe_header("whsec_test", _BODY, stale)
	assert await verifier.verify_webhook(_BODY, {"Stripe-Signature": header}) is False


async def test_stripe_rejects_a_wrong_secret() -> None:
	verifier = StripeWebhookVerifier("whsec_test")
	header = _stripe_header("whsec_other", _BODY, int(time.time()))
	assert await verifier.verify_webhook(_BODY, {"Stripe-Signature": header}) is False


async def test_stripe_execute_returns_the_payload_as_data() -> None:
	result = await StripeWebhookVerifier("whsec_test").execute({"type": "charge.succeeded"})
	assert result.ok is True
	assert result.data == {"type": "charge.succeeded"}


# ---------------------------------------------------------------- github


def _github_sig(secret: str, body: bytes) -> str:
	return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_github_accepts_a_correct_signature() -> None:
	verifier = GitHubWebhookVerifier("gh-secret")
	assert await verifier.verify_webhook(_BODY, {"X-Hub-Signature-256": _github_sig("gh-secret", _BODY)}) is True


async def test_github_accepts_a_lowercase_header_name() -> None:
	verifier = GitHubWebhookVerifier("gh-secret")
	assert await verifier.verify_webhook(_BODY, {"x-hub-signature-256": _github_sig("gh-secret", _BODY)}) is True


@pytest.mark.parametrize("header", ["", "sha1=deadbeef"])
async def test_github_rejects_a_signature_without_the_sha256_prefix(header: str) -> None:
	verifier = GitHubWebhookVerifier("gh-secret")
	assert await verifier.verify_webhook(_BODY, {"X-Hub-Signature-256": header}) is False


async def test_github_rejects_a_digest_for_a_different_body() -> None:
	verifier = GitHubWebhookVerifier("gh-secret")
	wrong = _github_sig("gh-secret", b'{"event":"other"}')
	assert await verifier.verify_webhook(_BODY, {"X-Hub-Signature-256": wrong}) is False


async def test_github_execute_returns_the_payload_as_data() -> None:
	result = await GitHubWebhookVerifier("gh-secret").execute({"action": "opened"})
	assert result.ok is True and result.data == {"action": "opened"}


# ---------------------------------------------------------------- http webhook


def test_http_connector_requires_a_url() -> None:
	with pytest.raises(ValueError, match="requires a URL"):
		HTTPWebhookConnector("")


async def test_http_connector_returns_decoded_json_on_success(base_url: str) -> None:
	result = await HTTPWebhookConnector(f"{base_url}/json").execute({"event": "ping"})
	assert result.ok is True
	assert result.data == {"accepted": True}
	assert result.status_code == 200


async def test_http_connector_falls_back_to_text_when_the_body_is_not_json(base_url: str) -> None:
	result = await HTTPWebhookConnector(f"{base_url}/text").execute({"event": "ping"})
	assert result.ok is True
	assert result.data == {"body": "plain ok"}


async def test_http_connector_reports_a_non_success_status(base_url: str) -> None:
	result = await HTTPWebhookConnector(f"{base_url}/rejected").execute({"event": "ping"})
	assert result.ok is False
	assert result.status_code == 500
	assert result.error == "HTTP 500: downstream exploded"


async def test_http_connector_reports_transport_failure_as_a_result() -> None:
	result = await HTTPWebhookConnector(_closed_port_url(), timeout=2.0).execute({"event": "ping"})
	assert result.ok is False
	assert result.error


async def test_http_connector_reports_invalid_payload_as_a_result(base_url: str) -> None:
	result = await HTTPWebhookConnector(f"{base_url}/json").execute(object())  # type: ignore[arg-type]
	assert result.ok is False
	assert "unsupported payload type" in (result.error or "")


# ---------------------------------------------------------------- slack


def test_slack_connector_requires_a_webhook_url() -> None:
	with pytest.raises(ValueError, match="webhook_url"):
		SlackConnector("")


async def test_slack_posts_text_and_blocks_to_the_webhook(base_url: str) -> None:
	result = await SlackConnector(f"{base_url}/text").execute(
		{"text": "deploy done", "blocks": [{"type": "section"}]}
	)
	assert result.ok is True
	assert result.data == {"response": "plain ok"}


async def test_slack_reports_a_non_success_status(base_url: str) -> None:
	result = await SlackConnector(f"{base_url}/rejected").execute({"text": "deploy done"})
	assert result.ok is False
	assert result.status_code == 500
	assert result.error == "Slack 500: downstream exploded"


async def test_slack_rejects_an_invalid_payload_without_sending(base_url: str) -> None:
	result = await SlackConnector(f"{base_url}/text").execute({"blocks": []})
	assert result.ok is False
	assert result.error.startswith("Slack: 'text' must be a non-empty string")


async def test_slack_reports_transport_failure_as_a_result() -> None:
	result = await SlackConnector(_closed_port_url()).execute({"text": "hi"})
	assert result.ok is False
	assert result.error
