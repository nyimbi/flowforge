"""SAML adapter configuration."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class SamlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    issuer: str = Field(min_length=1)
    idp_entity_id: str = Field(min_length=1)
    idp_sso_url: str = Field(min_length=1)
    idp_certificate_pem: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    clock_skew_seconds: int = Field(default=60, ge=0, le=3600)
