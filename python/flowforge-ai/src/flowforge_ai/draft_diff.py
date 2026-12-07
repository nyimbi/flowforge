"""Specified AI draft diff format (U22)."""

from __future__ import annotations

import difflib
import re
from typing import Mapping

from pydantic import BaseModel, ConfigDict, Field


class DraftInvalid(ValueError):
    """Raised when a model response is not a valid draft diff."""


class DraftDiff(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    unified_diff: str
    rationale: list[str] = Field(default_factory=list)
    jtbd_ids: list[str] = Field(default_factory=list)
    generator_versions: dict[str, str] = Field(default_factory=dict)
    applies_cleanly: bool = False


def format_diff(old: str, new: str, *, fromfile: str, tofile: str) -> str:
    """Build the canonical unified diff used by every provider."""
    return "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=fromfile, tofile=tofile, n=3,
    ))


def parse_diff(text: str) -> str:
    """Validate a unified diff and return it unchanged."""
    lines = text.splitlines()
    if not lines:
        raise DraftInvalid("empty diff")
    for line in lines:
        if not line.startswith((" ", "+", "-", "@@", "---", "+++")):
            raise DraftInvalid(f"bad diff line: {line[:40]}")
    return text


def apply_diff(files: Mapping[str, str], unified: str) -> dict[str, str]:
    """Apply a one-file diff in memory; never write to disk."""
    parse_diff(unified)
    lines = unified.splitlines()
    target = lines[1].removeprefix("+++ ").split("\t")[0] if len(lines) > 1 else ""
    source = lines[0].removeprefix("--- ").split("\t")[0] if lines else ""
    key = target if target in files else source
    if key not in files:
        raise DraftInvalid("diff target not found")
    original = files[key].splitlines(keepends=True)
    result: list[str] = []
    index = 0
    for line in lines[2:]:
        if line.startswith("@@"):
            match = re.match(r"@@ -(\d+)(?:,\d+)? \+", line)
            if not match:
                raise DraftInvalid("bad hunk header")
            index = max(0, int(match.group(1)) - 1)
        elif line.startswith(" "):
            if index >= len(original) or original[index].rstrip("\n") != line[1:]:
                raise DraftInvalid("context mismatch")
            result.append(original[index])
            index += 1
        elif line.startswith("-"):
            if index >= len(original) or original[index].rstrip("\n") != line[1:]:
                raise DraftInvalid("removed line mismatch")
            index += 1
        else:  # parse_diff guarantees a '+' line here
            result.append(line[1:] + "\n")
    result.extend(original[index:])
    updated = dict(files)
    updated[key] = "".join(result)
    return updated


def verify_application(files: Mapping[str, str], diff: DraftDiff) -> bool:
    """Compute applies_cleanly; never trust the model's boolean."""
    try:
        applied = apply_diff(files, diff.unified_diff)
    except DraftInvalid:
        return False
    return any(applied[key] != files[key] for key in applied)
