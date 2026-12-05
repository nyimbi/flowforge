"""Deterministic workflow lint (M6 AI-05). Pure."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .workflow_def import WorkflowDef


@dataclass(frozen=True)
class LintIssue:
    code: str
    message: str
    state: str | None = None
    transition: str | None = None


def lint_workflow(wd: WorkflowDef) -> list[LintIssue]:
    issues: list[LintIssue] = []
    state_names = {s.name for s in wd.states}
    # unreachable states (no incoming transition and not initial)
    incoming = {t.to_state for t in wd.transitions}
    for s in wd.states:
        if s.name != wd.initial_state and s.name not in incoming and not str(s.kind).startswith("terminal"):
            issues.append(LintIssue("unreachable_state", f"state {s.name!r} is unreachable", state=s.name))
    # dead-end non-terminal states
    outgoing = {t.from_state for t in wd.transitions}
    for s in wd.states:
        if s.name not in outgoing and not str(s.kind).startswith("terminal"):
            issues.append(LintIssue("dead_end", f"state {s.name!r} has no outgoing transitions", state=s.name))
    # duplicate transitions
    seen = set()
    for t in wd.transitions:
        key = (t.from_state, t.event)
        if key in seen:
            issues.append(LintIssue("duplicate_transition", f"duplicate transition {t.id!r}", transition=t.id))
        seen.add(key)
    # missing guard on manual_review? advisory
    return issues
