"""Twilio and HubSpot send real HTTP to a loopback server.

Each test points the connector's host constant at a stdlib server that records
the request and returns a scripted response. Nothing is mocked: the connector
builds, sends, and parses a real request.
"""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from flowforge_connectors import hubspot as hubspot_mod
from flowforge_connectors import twilio as twilio_mod
from flowforge_connectors.hubspot import HubSpotConnector
from flowforge_connectors.twilio import TwilioSMSConnector


@dataclass
class _Recorder:
	status: int = 200
	body: bytes = b"{}"
	requests: list[dict[str, Any]] = field(default_factory=list)


class _Handler(BaseHTTPRequestHandler):
	def _handle(self) -> None:
		length = int(self.headers.get("Content-Length", "0"))
		raw = self.rfile.read(length)
		rec: _Recorder = self.server.recorder  # type: ignore[attr-defined]
		rec.requests.append({
			"method": self.command,
			"path": self.path,
			"headers": {k.lower(): v for k, v in self.headers.items()},
			"body": raw,
		})
		self.send_response(rec.status)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(rec.body)))
		self.end_headers()
		self.wfile.write(rec.body)

	do_POST = _handle
	do_PATCH = _handle

	def log_message(self, format: str, *args: object) -> None:
		return


@pytest.fixture()
def recorder() -> Iterator[_Recorder]:
	rec = _Recorder()
	server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
	server.recorder = rec  # type: ignore[attr-defined]
	thread = threading.Thread(target=server.serve_forever, daemon=True)
	thread.start()
	rec.base = f"http://127.0.0.1:{server.server_address[1]}"  # type: ignore[attr-defined]
	try:
		yield rec
	finally:
		server.shutdown()
		server.server_close()


def _closed_base() -> str:
	with socket.socket() as probe:
		probe.bind(("127.0.0.1", 0))
		port = probe.getsockname()[1]
	return f"http://127.0.0.1:{port}"


# ---------------------------------------------------------------- Twilio


def test_twilio_requires_all_credentials() -> None:
	with pytest.raises(ValueError, match="requires account_sid"):
		TwilioSMSConnector("", "tok", "+1555")


async def test_twilio_sends_form_encoded_sms_and_returns_sid(recorder: _Recorder, monkeypatch) -> None:
	monkeypatch.setattr(twilio_mod, "_TWILIO_SMS_URL", recorder.base + "/Accounts/{account_sid}/Messages.json")
	recorder.body = json.dumps({"sid": "SM1", "status": "queued"}).encode()
	connector = TwilioSMSConnector("AC1", "secret", "+15550001")

	result = await connector.execute({"to": "+15550002", "body": "hi"})

	assert result.ok is True
	assert result.data == {"sid": "SM1", "status": "queued"}
	sent = recorder.requests[0]
	assert sent["method"] == "POST"
	assert sent["path"] == "/Accounts/AC1/Messages.json"
	assert b"To=%2B15550002" in sent["body"]
	assert b"Body=hi" in sent["body"]
	assert sent["headers"]["authorization"].startswith("Basic ")


async def test_twilio_rejects_a_payload_without_to_or_body(recorder: _Recorder) -> None:
	connector = TwilioSMSConnector("AC1", "secret", "+15550001")
	result = await connector.execute({"to": "+15550002"})
	assert result.ok is False
	assert "'to' and 'body' required" in (result.error or "")
	assert recorder.requests == []


async def test_twilio_reports_a_provider_error_with_its_status(recorder: _Recorder, monkeypatch) -> None:
	monkeypatch.setattr(twilio_mod, "_TWILIO_SMS_URL", recorder.base + "/Accounts/{account_sid}/Messages.json")
	recorder.status = 400
	recorder.body = b'{"message":"invalid to"}'
	result = await TwilioSMSConnector("AC1", "secret", "+15550001").execute({"to": "x", "body": "hi"})
	assert result.ok is False
	assert result.status_code == 400
	assert "invalid to" in (result.error or "")


async def test_twilio_reports_a_transport_failure_as_an_error_result(monkeypatch) -> None:
	monkeypatch.setattr(twilio_mod, "_TWILIO_SMS_URL", _closed_base() + "/Accounts/{account_sid}/Messages.json")
	result = await TwilioSMSConnector("AC1", "secret", "+15550001").execute({"to": "x", "body": "hi"})
	assert result.ok is False
	assert result.error


# ---------------------------------------------------------------- HubSpot


def test_hubspot_requires_an_api_key() -> None:
	with pytest.raises(ValueError, match="requires an api_key"):
		HubSpotConnector("")


@pytest.mark.parametrize(
	("op", "method", "path"),
	[
		("create_contact", "POST", "/crm/v3/objects/contacts"),
		("update_contact", "PATCH", "/crm/v3/objects/contacts/42"),
		("create_deal", "POST", "/crm/v3/objects/deals"),
		("update_deal", "PATCH", "/crm/v3/objects/deals/42"),
	],
)
async def test_hubspot_routes_each_operation_to_its_endpoint(
	recorder: _Recorder, monkeypatch, op: str, method: str, path: str
) -> None:
	monkeypatch.setattr(hubspot_mod, "_HUBSPOT_API", recorder.base)
	recorder.body = b'{"id":"42"}'
	payload: dict[str, Any] = {"op": op, "properties": {"email": "a@b.c"}}
	if op.startswith("update"):
		payload["id"] = "42"

	result = await HubSpotConnector("tok").execute(payload)

	assert result.ok is True
	assert result.data == {"id": "42"}
	sent = recorder.requests[0]
	assert sent["method"] == method
	assert sent["path"] == path
	assert sent["headers"]["authorization"] == "Bearer tok"
	assert json.loads(sent["body"]) == {"properties": {"email": "a@b.c"}}


async def test_hubspot_reports_an_api_error_with_its_status(recorder: _Recorder, monkeypatch) -> None:
	monkeypatch.setattr(hubspot_mod, "_HUBSPOT_API", recorder.base)
	recorder.status = 409
	recorder.body = b'{"message":"contact exists"}'
	result = await HubSpotConnector("tok").execute({"op": "create_contact", "properties": {}})
	assert result.ok is False
	assert result.status_code == 409
	assert "contact exists" in (result.error or "")


async def test_hubspot_reports_a_transport_failure_as_an_error_result(monkeypatch) -> None:
	monkeypatch.setattr(hubspot_mod, "_HUBSPOT_API", _closed_base())
	result = await HubSpotConnector("tok").execute({"op": "create_deal", "properties": {}})
	assert result.ok is False
	assert result.error


async def test_hubspot_rejects_an_unknown_operation_before_sending(recorder: _Recorder, monkeypatch) -> None:
	monkeypatch.setattr(hubspot_mod, "_HUBSPOT_API", recorder.base)
	result = await HubSpotConnector("tok").execute({"op": "delete_contact", "properties": {}})
	assert result.ok is False
	assert "unknown op" in (result.error or "")
	assert recorder.requests == []
