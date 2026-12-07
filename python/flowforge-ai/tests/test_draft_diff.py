"""U22: specified, verified AI draft diff format."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge_ai.draft_diff import (
    DraftDiff,
    DraftInvalid,
    apply_diff,
    format_diff,
    parse_diff,
    verify_application,
)


def test_format_parse_apply_and_verify():
    old = "a\nb\nc\n"
    new = "a\nB\nc\n"
    unified = format_diff(old, new, fromfile="old.txt", tofile="new.txt")
    assert parse_diff(unified) == unified
    applied = apply_diff({"new.txt": old}, unified)
    assert applied["new.txt"] == new
    diff = DraftDiff(unified_diff=unified, applies_cleanly=True)
    assert verify_application({"new.txt": old}, diff) is True


def test_rejections():
    with pytest.raises(DraftInvalid, match="empty diff"):
        parse_diff("")
    with pytest.raises(DraftInvalid, match="bad diff line"):
        parse_diff("--- a\n+++ b\n@@ -1 +1 @@\ngarbage\n")
    with pytest.raises(DraftInvalid, match="bad hunk header"):
        apply_diff({"b": "a\n"}, "--- a\n+++ b\n@@ bad\n a\n+b\n")
    with pytest.raises(DraftInvalid, match="context mismatch"):
        apply_diff({"b": "x\n"}, "--- a\n+++ b\n@@ -1 +1 @@\n a\n+b\n")
    with pytest.raises(DraftInvalid, match="removed line mismatch"):
        apply_diff({"b": "x\n"}, "--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n")
    with pytest.raises(DraftInvalid, match="target not found"):
        apply_diff({"other": "a\n"}, "--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n")
    with pytest.raises(ValidationError):
        DraftDiff(unified_diff="x", bogus=1)  # type: ignore[call-arg]
    assert verify_application({"b": "a\n"}, DraftDiff(unified_diff="--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n")) is True


def test_plus_only_tail_and_failed_verify():
    unified = "--- a\n+++ b\n@@ -1 +1,2 @@\n-a\n+b\n+extra\n"
    applied = apply_diff({"b": "a\n"}, unified)
    assert applied["b"] == "b\nextra\n"
    assert verify_application({"b": "a\n"}, DraftDiff(unified_diff="garbage")) is False


def test_consecutive_added_lines_continue_loop():
    unified = "--- a\n+++ b\n@@ -1 +1,3 @@\n-a\n+b\n+c\n z\n"
    assert apply_diff({"b": "a\nz\n"}, unified)["b"] == "b\nc\nz\n"
