from __future__ import annotations

import hashlib
from pathlib import Path

from flowforge_ai.prompt import PROMPT_BYTES, PROMPT_SHA256


def test_prompt_hash():
    assert PROMPT_SHA256 == hashlib.sha256(PROMPT_BYTES).hexdigest()


def test_prompt_hash_changes_on_modification(tmp_path):
    p = tmp_path / "x.md"
    p.write_bytes(b"hello")
    assert hashlib.sha256(p.read_bytes()).hexdigest() != PROMPT_SHA256
