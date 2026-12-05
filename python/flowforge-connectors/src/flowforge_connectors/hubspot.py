"""HubSpot CRM connector — create/update contacts and deals."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .base import ConnectorBase, ConnectorResult, PayloadInput
from .http_policy import HTTPRequestPolicy, send_with_policy
from .payloads import HubSpotObjectPayload, PayloadValidationError

_log = logging.getLogger(__name__)
_HUBSPOT_API = "https://api.hubapi.com"
_ROUTES: dict[str, tuple[str, str]] = {
	"create_contact": ("POST", "/crm/v3/objects/contacts"),
	"update_contact": ("PATCH", "/crm/v3/objects/contacts/{id}"),
	"create_deal": ("POST", "/crm/v3/objects/deals"),
	"update_deal": ("PATCH", "/crm/v3/objects/deals/{id}"),
}


class HubSpotConnector(ConnectorBase):
	"""Create or update HubSpot contacts and deals via the v3 API.

	Supports operations: ``create_contact``, ``update_contact``,
	``create_deal``, ``update_deal``.
	"""

	connector_id = "hubspot"
	payload_models = {"object": HubSpotObjectPayload}

	def __init__(self, api_key: str, *, policy: HTTPRequestPolicy | None = None) -> None:
		if not api_key:
			raise ValueError("HubSpotConnector requires an api_key")
		self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
		self._policy = policy

	async def execute(self, payload: PayloadInput) -> ConnectorResult:
		try:
			model = HubSpotObjectPayload.from_payload(payload)
		except PayloadValidationError as exc:
			return ConnectorResult(ok=False, error=str(exc))
		op = model.op
		properties = model.properties
		object_id = model.id

		method, path = _ROUTES[op]
		url = _HUBSPOT_API + path.format(id=object_id)
		try:
			async with httpx.AsyncClient(timeout=15.0) as client:
				r = await send_with_policy(
					connector_id=self.connector_id,
					policy=self._policy,
					send=lambda: client.request(method, url, json={"properties": properties}, headers=self._headers),
				)

			if r.is_success:
				return ConnectorResult(ok=True, data=r.json(), status_code=r.status_code)
			return ConnectorResult(ok=False, error=f"HubSpot {r.status_code}: {r.text[:200]}", status_code=r.status_code)
		except Exception as exc:
			_log.error("HubSpotConnector.execute failed: %s", exc)
			return ConnectorResult(ok=False, error=str(exc))
