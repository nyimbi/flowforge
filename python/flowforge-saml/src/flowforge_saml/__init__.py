"""FlowForge SAML 2.0 federation adapter."""

from .assertion import (
    FederationError,
    clear_replay_cache,
    decode_post_binding,
    metadata_document,
    verify_assertion,
)
from .config import SamlConfig
from .router import build_saml_router, config_from_env
from .extractor import SamlPrincipalExtractor

__all__ = [
	"build_saml_router",
	"config_from_env",
    "FederationError",
    "SamlConfig",
    "SamlPrincipalExtractor",
    "clear_replay_cache",
    "decode_post_binding",
    "metadata_document",
    "verify_assertion",
]
