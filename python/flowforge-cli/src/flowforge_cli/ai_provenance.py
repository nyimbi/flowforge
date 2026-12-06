"""AI draft provenance (M6 U6-8). Provenance lives in the spec file, never in generated code."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def build_provenance(*, model: str, prompt_sha256: str, generated_at: datetime | None = None) -> dict[str, str]:
    return {
        "model": model,
        "prompt_sha256": prompt_sha256,
        "generated_at": (generated_at or datetime.now(timezone.utc)).isoformat(),
    }


def with_provenance(spec: dict[str, Any], provenance: dict[str, str]) -> dict[str, Any]:
    out = dict(spec)
    out["provenance"] = provenance
    return out
