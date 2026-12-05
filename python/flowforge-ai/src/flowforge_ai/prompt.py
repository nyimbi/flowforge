"""Versioned workflow draft prompt (M6 U6-3)."""

from __future__ import annotations

import hashlib
from pathlib import Path

_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "workflow_draft.md"
PROMPT_BYTES = _PROMPT_PATH.read_bytes()
PROMPT_SHA256 = hashlib.sha256(PROMPT_BYTES).hexdigest()
PROMPT_TEXT = PROMPT_BYTES.decode("utf-8")


def render(description: str) -> str:
    return PROMPT_TEXT.replace("{{description}}", description, 1)
