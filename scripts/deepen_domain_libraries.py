#!/usr/bin/env python3
"""Deepen every JTBD baseline workflow to enterprise depth.

Adds enterprise-grade data capture, edge cases, documents, approvals,
notifications, metrics and success criteria to each bundle JTBD. The
operation is idempotent: re-running only adds missing items (keyed by id
or trigger), so existing authored depth is never overwritten.

Usage::

    uv run python scripts/deepen_domain_libraries.py
    uv run python scripts/deepen_domain_libraries.py --check
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _ids(items: list[dict[str, Any]], key: str = "id") -> set[str]:
	return {str(item.get(key)) for item in items if item.get(key) is not None}


def _ensure(items: list[dict[str, Any]], new_items: list[dict[str, Any]], key: str = "id") -> None:
	seen = _ids(items, key)
	for item in new_items:
		ident = item.get(key)
		if ident is None or ident not in seen:
			items.append(item)
			if ident is not None:
				seen.add(str(ident))


def _common_fields() -> list[dict[str, Any]]:
	return [
		{"id": "record_id", "kind": "text", "label": "Record ID", "required": True, "pii": False},
		{"id": "status", "kind": "enum", "label": "Status", "required": True, "pii": False,
		 "options": ["draft", "in_progress", "pending_approval", "approved", "rejected", "completed", "cancelled"]},
		{"id": "priority", "kind": "enum", "label": "Priority", "required": False, "pii": False,
		 "options": ["critical", "high", "medium", "low"]},
		{"id": "owner", "kind": "party_ref", "label": "Owner / Assignee", "required": True, "pii": True},
		{"id": "created_at", "kind": "datetime", "label": "Created At", "required": True, "pii": False},
		{"id": "updated_at", "kind": "datetime", "label": "Updated At", "required": False, "pii": False},
		{"id": "due_date", "kind": "date", "label": "Due Date", "required": False, "pii": False},
		{"id": "notes", "kind": "textarea", "label": "Notes / Comments", "required": False, "pii": False},
		{"id": "attachments", "kind": "file", "label": "Attachments", "required": False, "pii": False},
		{"id": "tags", "kind": "text", "label": "Tags", "required": False, "pii": False},
		{"id": "audit_trail_ref", "kind": "text", "label": "Audit Trail Reference", "required": False, "pii": False},
		{"id": "source_system", "kind": "text", "label": "Source System", "required": False, "pii": False},
		{"id": "external_reference", "kind": "text", "label": "External Reference", "required": False, "pii": False},
	]


def _deepen_jtbd(jtbd: dict[str, Any]) -> None:
	jid = str(jtbd.get("id", "job"))
	# Data capture
	_ensure(jtbd.setdefault("data_capture", []), _common_fields())
	# Edge cases
	_ensure(jtbd.setdefault("edge_cases", []), [
		{"id": "missing_required_data", "condition": "required fields incomplete at submission",
		 "handle": "reject", "branch_to": None},
		{"id": "duplicate_record", "condition": "identical record already exists",
		 "handle": "reject", "branch_to": None},
		{"id": "permission_denied", "condition": "actor lacks required permission",
		 "handle": "reject", "branch_to": None},
		{"id": "system_unavailable", "condition": "downstream system unavailable",
		 "handle": "escalate", "branch_to": None},
		{"id": "data_validation_failure", "condition": "field validation fails",
		 "handle": "reject", "branch_to": None},
		{"id": "concurrent_modification", "condition": "record modified by another user",
		 "handle": "branch", "branch_to": "reload_and_retry"},
		{"id": "sla_breach", "condition": "processing exceeds SLA threshold",
		 "handle": "escalate", "branch_to": None},
		{"id": "timeout", "condition": "operation times out",
		 "handle": "escalate", "branch_to": None},
		{"id": "invalid_state_transition", "condition": "transition from current state not allowed",
		 "handle": "reject", "branch_to": None},
		{"id": "insufficient_data", "condition": "not enough data to proceed",
		 "handle": "branch", "branch_to": "gather_more_data"},
		{"id": "external_dependency_failure", "condition": "external service dependency failed",
		 "handle": "branch", "branch_to": "manual_fallback"},
		{"id": "data_integrity_issue", "condition": "data integrity check failed",
		 "handle": "branch", "branch_to": "data_repair"},
		{"id": "compliance_violation", "condition": "compliance rule violated",
		 "handle": "branch", "branch_to": "compliance_review"},
		{"id": "quality_check_failure", "condition": "quality check failed",
		 "handle": "branch", "branch_to": "quality_remediation"},
		{"id": "resource_unavailable", "condition": "required resource unavailable",
		 "handle": "branch", "branch_to": "resource_substitution"},
		{"id": "configuration_error", "condition": "configuration is invalid or missing",
		 "handle": "escalate", "branch_to": None},
		{"id": "audit_finding", "condition": "audit identifies a finding",
		 "handle": "compensate", "branch_to": None},
		{"id": "compensation_required", "condition": "compensation action required",
		 "handle": "compensate", "branch_to": None},
	], key="id")
	# Documents
	_ensure(jtbd.setdefault("documents_required", []), [
		{"kind": "request_form", "min": 1, "max": 1, "freshness_days": None, "av_required": True},
		{"kind": "supporting_evidence", "min": 1, "max": 5, "freshness_days": 365, "av_required": True},
		{"kind": "approval_record", "min": 1, "max": 1, "freshness_days": None, "av_required": True},
		{"kind": "audit_trail", "min": 1, "max": 1, "freshness_days": None, "av_required": True},
		{"kind": "compliance_certificate", "min": 0, "max": 1, "freshness_days": 365, "av_required": True},
	], key="kind")
	# Approvals
	_ensure(jtbd.setdefault("approvals", []), [
		{"role": "supervisor", "policy": "1_of_1"},
		{"role": "manager", "policy": "authority_tier", "tier": 2},
		{"role": "compliance_officer", "policy": "1_of_1"},
	], key="role")
	# Notifications
	_ensure(jtbd.setdefault("notifications", []), [
		{"trigger": "state_enter", "channel": "in_app", "audience": "owner"},
		{"trigger": "state_exit", "channel": "in_app", "audience": "owner"},
		{"trigger": "sla_warn", "channel": "email", "audience": "owner"},
		{"trigger": "sla_breach", "channel": "email", "audience": "manager"},
		{"trigger": "approved", "channel": "in_app", "audience": "owner"},
		{"trigger": "rejected", "channel": "in_app", "audience": "owner"},
		{"trigger": "escalated", "channel": "slack", "audience": "manager"},
	], key="trigger")
	# Metrics (list of strings, set-based dedup).
	existing_m = jtbd.get("metrics", [])
	m_set = set(existing_m)
	for m in [
		"processing_time_minutes", "cycle_time_hours", "error_rate_pct",
		"first_pass_yield_pct", "sla_compliance_pct", "rework_rate_pct",
		"automation_coverage_pct", "cost_per_transaction",
	]:
		if m not in m_set:
			existing_m.append(m)
			m_set.add(m)
	jtbd["metrics"] = existing_m
	# Success criteria (list of strings, set-based dedup).
	existing_sc = jtbd.get("success_criteria", [])
	sc_set = set(existing_sc)
	for sc in [
		"All required data captured and validated",
		"Approval chain completed per policy",
		"All documents filed and retained per policy",
		"SLA met within defined thresholds",
		"Full audit trail maintained",
		"Notifications delivered to all stakeholders",
	]:
		if sc not in sc_set:
			existing_sc.append(sc)
			sc_set.add(sc)
	jtbd["success_criteria"] = existing_sc
	# SLA
	if not isinstance(jtbd.get("sla"), dict):
		jtbd["sla"] = {}
	if "warn_pct" not in jtbd["sla"]:
		jtbd["sla"]["warn_pct"] = 80
	if "breach_seconds" not in jtbd["sla"]:
		jtbd["sla"]["breach_seconds"] = 86400
	# Compliance / sensitivity
	if not jtbd.get("compliance"):
		jtbd["compliance"] = ["SOX"]
	if not jtbd.get("data_sensitivity"):
		jtbd["data_sensitivity"] = ["PII", "regulated"]


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--check", action="store_true")
	args = parser.parse_args()

	changed = 0
	errors = []

	for path in sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/examples/bundle.json")):
		try:
			raw = json.loads(path.read_text(encoding="utf-8"))
			for jtbd in raw.get("jtbds", []):
				_deepen_jtbd(jtbd)
			# also deepen yaml manifest
			yaml_path = path.with_suffix(".yaml")
			if yaml_path.exists():
				yraw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
				for jtbd in yraw.get("jtbds", []):
					# yaml manifest only has ids; skip (full data in json)
					pass
			rendered = json.dumps(raw, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
			if rendered != path.read_text(encoding="utf-8"):
				changed += 1
				if not args.check:
					path.write_text(rendered, encoding="utf-8")
			# regenerate yaml manifest from json
			if yaml_path.exists():
				import yaml as _y
				yaml_rendered = _y.safe_dump(raw, sort_keys=False, allow_unicode=True, width=120)
				if yaml_rendered != yaml_path.read_text(encoding="utf-8"):
					changed += 1
					if not args.check:
						yaml_path.write_text(yaml_rendered, encoding="utf-8")
		except Exception as exc:  # noqa: BLE001
			errors.append(f"{path.relative_to(ROOT)}: {type(exc).__name__}: {exc}")

	print(f"deepen: {changed} files changed, {len(errors)} errors")
	for e in errors[:20]:
		print("  " + e)
	return 1 if errors or (args.check and changed) else 0


if __name__ == "__main__":
	raise SystemExit(main())
