"""Twilio SMS connector."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .base import ConnectorBase, ConnectorResult, PayloadInput
from .http_policy import HTTPRequestPolicy, send_with_policy
from .payloads import PayloadValidationError, TwilioSMSPayload

_log = logging.getLogger(__name__)
_TWILIO_SMS_URL = "https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"


class TwilioSMSConnector(ConnectorBase):
	"""Send SMS via the Twilio REST API."""

	connector_id = "twilio_sms"
	payload_models = {"send_sms": TwilioSMSPayload}

	def __init__(
		self,
		account_sid: str,
		auth_token: str,
		from_number: str,
		*,
		policy: HTTPRequestPolicy | None = None,
	) -> None:
		if not account_sid or not auth_token or not from_number:
			raise ValueError("TwilioSMSConnector requires account_sid, auth_token, from_number")
		self._sid = account_sid
		self._token = auth_token
		self._from = from_number
		self._policy = policy

	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		try:
			model = TwilioSMSPayload.from_payload(payload)
		except PayloadValidationError:
			return ConnectorResult(ok=False, error="Twilio: 'to' and 'body' required in payload")
		url = _TWILIO_SMS_URL.format(account_sid=self._sid)
		data = {"To": model.to, "From": self._from, "Body": model.body}
		try:
			async with httpx.AsyncClient(timeout=15.0) as client:
				r = await send_with_policy(
					connector_id=self.connector_id,
					policy=self._policy,
					send=lambda: client.post(
						url,
						data=data,
						auth=(self._sid, self._token),
					),
				)
			if r.is_success:
				j = r.json()
				return ConnectorResult(ok=True, data={"sid": j.get("sid", ""), "status": j.get("status", "")})
			return ConnectorResult(ok=False, error=f"Twilio {r.status_code}: {r.text[:200]}", status_code=r.status_code)
		except Exception as exc:
			_log.error("TwilioSMSConnector.execute failed: %s", exc)
			return ConnectorResult(ok=False, error=str(exc))
