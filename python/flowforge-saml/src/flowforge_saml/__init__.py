"""FlowForge SAML 2.0 federation adapter."""

from .assertion import (
    FederationError,
    clear_replay_cache,
    decode_post_binding,
    metadata_document,
    verify_assertion,
)
from .config import SamlConfig
from .extractor import SamlPrincipalExtractor

__all__ = [
    "FederationError",
    "SamlConfig",
    "SamlPrincipalExtractor",
    "clear_replay_cache",
    "decode_post_binding",
    "metadata_document",
    "verify_assertion",
]
