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
    # Additional deterministic rules (M6 U6-5).
    for s in wd.states:
        if str(s.kind).startswith("terminal"):
            continue
        if s.kind == "manual_review" and s.sla is None:
            issues.append(LintIssue("sla_missing", f"state {s.name!r} has no SLA", state=s.name))
        if s.sla is not None and not wd.escalations:
            issues.append(LintIssue(
                "escalation_missing", f"state {s.name!r} has an SLA but no escalation",
                state=s.name,
            ))
        if s.name in outgoing and not any(
            str(t.event).endswith(("_failed", "_error")) for t in wd.transitions
            if t.from_state == s.name
        ):
            issues.append(LintIssue(
                "no_error_path", f"state {s.name!r} has no failure transition", state=s.name,
            ))
    if wd.states and not any(
        str(s.kind).startswith("terminal") for s in wd.states
    ):
        issues.append(LintIssue("no_failure_path", "workflow has no terminal state"))
    for s in wd.states:
        if s.name != wd.initial_state and s.name not in incoming:
            issues.append(LintIssue(
                "orphan_state_flagged", f"state {s.name!r} is an orphan", state=s.name,
            ))
    return issues
