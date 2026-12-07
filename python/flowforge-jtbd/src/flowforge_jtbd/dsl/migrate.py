"""Forward migration of authored JTBD libraries to the canonical spec.

The domain libraries were authored before the canonical ``JtbdSpec``
contract settled. This module maps those descriptors and bundles onto the
current shape. Legacy detail that has no canonical home is preserved under
``annotations`` so no domain knowledge is discarded.

This is a one-way migration: no legacy format is emitted, and callers are
not expected to round-trip old documents through it.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from .spec import (
    SENSITIVE_FIELD_KINDS,
    STANDARD_COMPLIANCE_REGIMES,
    STANDARD_DATA_SENSITIVITY_TAGS,
)

KIND_ALIASES: dict[str, str] = {
    "url": "text",
    "identifier": "text",
    "bool": "boolean",
    "code": "text",
    "integer": "number",
    "list": "text",
    "string": "text",
}

CANONICAL_STAGES: tuple[str, ...] = (
    "discover", "execute", "error_handle", "report", "audit",
)

CANONICAL_CHANNELS: frozenset[str] = frozenset(
    {"email", "sms", "slack", "webhook", "in_app", "mail", "push"}
)

CANONICAL_HANDLES: frozenset[str] = frozenset(
    {"branch", "reject", "escalate", "compensate", "loop"}
)

CANONICAL_POLICIES: frozenset[str] = frozenset(
    {"1_of_1", "2_of_2", "n_of_m", "authority_tier"}
)

_SPEC_TOP_KEYS: frozenset[str] = frozenset({
    "id", "title", "version", "spec_hash", "parent_version_id", "replaced_by",
    "status", "actor", "situation", "motivation", "outcome", "success_criteria",
    "edge_cases", "data_capture", "documents_required", "approvals", "sla",
    "notifications", "metrics", "requires", "compliance", "data_sensitivity",
    "annotations", "created_by", "published_by",
})

_BUNDLE_TOP_KEYS: frozenset[str] = frozenset({"project", "shared", "jtbds"})
_PROJECT_KEYS: frozenset[str] = frozenset({
    "name", "package", "domain", "tenancy", "languages", "currencies",
    "frontend_framework", "frontend", "design", "compliance",
    "data_sensitivity", "annotations", "inherits",
})
_SHARED_KEYS: frozenset[str] = frozenset({"roles", "permissions", "entities"})


def _as_text(value: Any) -> str:
	if isinstance(value, str):
		return value
	return json.dumps(value, sort_keys=True, ensure_ascii=False)


def normalize_id(value: str) -> str:
	"""Map an authored id onto the canonical lowercase snake_case form."""
	text = re.sub(r"[^a-zA-Z0-9]+", "_", str(value)).strip("_").lower()
	if not text:
		return "jtbd"
	if not re.match(r"^[a-z]", text):
		text = "jtbd_" + text
	return text


def _as_str_list(value: Any) -> list[str]:
	if value is None:
		return []
	if isinstance(value, str):
		return [value]
	if isinstance(value, (list, tuple)):
		return [_as_text(item) for item in value]
	return [_as_text(value)]


def map_compliance(value: str) -> str:
	"""Map a jurisdiction-specific regime onto a canonical governance bucket.

	The original string is preserved by :func:`migrate_jtbd` under
	``annotations['compliance_detail']``; the canonical value is only a
	coarse control-family tag.
	"""
	upper = value.upper()
	checks = (
		("GDPR", "GDPR"), ("CCPA", "CCPA"), ("CPRA", "CCPA"),
		("HIPAA", "HIPAA"), ("PHI", "HIPAA"), ("HITECH", "HIPAA"),
		("PCI", "PCI-DSS"), ("ISO27001", "ISO27001"), ("ISO 27001", "ISO27001"),
		("SOC2", "SOC2"), ("SOC 2", "SOC2"), ("NIST", "NIST-800-53"),
		("SOX", "SOX"), ("SARBANES", "SOX"),
	)
	for needle, mapped in checks:
		if needle in upper:
			return mapped
	return "SOX"


def _map_sensitivity(value: Any) -> str:
	text = _as_text(value)
	upper = text.upper()
	if "PHI" in upper or "HEALTH" in upper or "MEDICAL" in upper:
		return "PHI"
	if "PCI" in upper or "CARD" in upper:
		return "PCI"
	if "SECRET" in upper or "CREDENTIAL" in upper or "PASSWORD" in upper:
		return "secrets"
	if "PII" in upper or "PERSONAL" in upper or "FINANCIAL" in upper:
		return "PII"
	return "regulated"


def _map_channel(value: Any) -> str:
	text = _as_text(value).lower()
	if text in CANONICAL_CHANNELS:
		return text
	if "sms" in text or "text" in text:
		return "sms"
	if "slack" in text:
		return "slack"
	if "webhook" in text or "api" in text or "feed" in text or "edi" in text:
		return "webhook"
	if "push" in text or "portal" in text or "in_app" in text or "queue" in text:
		return "in_app"
	if "mail" in text or "postal" in text or "letter" in text or "filing" in text:
		return "mail"
	return "email"


def _map_handle(edge: dict[str, Any]) -> str:
	raw = edge.get("handle")
	if isinstance(raw, str) and raw in CANONICAL_HANDLES:
		return raw
	text = " ".join(
		_as_text(edge.get(key))
		for key in ("action", "handling", "severity", "description", "condition")
	).lower()
	if "branch" in text or "route" in text or "escalat" in text:
		return "branch"
	if "reject" in text or "deny" in text or "declin" in text:
		return "reject"
	if "compensat" in text or "refund" in text:
		return "compensate"
	if "loop" in text or "repeat" in text or "retry" in text:
		return "loop"
	return "escalate"


def _map_policy(raw: dict[str, Any]) -> tuple[str, dict[str, Any]]:
	value = raw.get("policy")
	if isinstance(value, str) and value in CANONICAL_POLICIES:
		if value == "n_of_m":
			n = raw.get("n")
			return value, {"n": int(n) if isinstance(n, int) else 2}
		if value == "authority_tier":
			tier = raw.get("tier")
			return value, {"tier": int(tier) if isinstance(tier, int) else 2}
		return value, {}
	text = " ".join(_as_text(raw.get(key)) for key in ("id", "role", "when", "rationale", "description")).lower()
	if "supervisor" in text or "manager" in text or "counsel" in text or "tier" in text:
		tier = raw.get("tier")
		return "authority_tier", {"tier": int(tier) if isinstance(tier, int) else 2}
	if any(token in text for token in ("two", "dual", "second", "2_of_2")):
		return "2_of_2", {}
	if "n_of_m" in text or any(token in text for token in ("committee", "board", "quorum")):
		return "n_of_m", {"n": 2}
	return "1_of_1", {}


def _migrate_field(raw: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
	field = dict(raw)
	original_kind = field.get("kind")
	sensitive = original_kind in SENSITIVE_FIELD_KINDS
	kind = original_kind
	if kind in KIND_ALIASES:
		notes.setdefault("field_kind_detail", {})[field.get("id", "?")] = kind
		field["kind"] = KIND_ALIASES[kind]
		kind = field["kind"]
	extra_keys = set(field) - {
		"id", "kind", "label", "required", "pii", "validation", "sensitivity",
	}
	if extra_keys:
		notes.setdefault("field_detail", {})[field.get("id", "?")] = {
			key: field[key] for key in sorted(extra_keys)
		}
	if "pii" not in field:
		field["pii"] = sensitive
	sensitivity_raw = field.get("sensitivity")
	if sensitivity_raw is not None:
		tags = sensitivity_raw if isinstance(sensitivity_raw, list) else [sensitivity_raw]
		mapped = []
		for tag in tags:
			value = _map_sensitivity(tag)
			if value not in mapped:
				mapped.append(value)
		field["sensitivity"] = mapped
		notes.setdefault("sensitivity_detail", {})[field.get("id", "?")] = _as_str_list(sensitivity_raw)
	else:
		field.pop("sensitivity", None)
	validation = dict(field.get("validation") or {})
	for key in ("options", "values", "enum", "code_system", "hipaa_identifier", "description"):
		if key in field:
			validation[key] = field.pop(key)
	if validation:
		field["validation"] = validation
	else:
		field.pop("validation", None)
	return {
		key: field[key]
		for key in ("id", "kind", "label", "required", "pii", "validation", "sensitivity")
		if key in field
	}


def _migrate_edge(edge: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
	extra_keys = set(edge) - {"id", "condition", "handle", "branch_to"}
	if extra_keys:
		notes.setdefault("edge_case_detail", {})[edge.get("id", "?")] = {
			key: edge[key] for key in sorted(extra_keys)
		}
	condition = edge.get("condition") or edge.get("description") or edge.get("action") or ""
	handle = _map_handle(edge)
	branch_to = edge.get("branch_to")
	if handle == "branch" and not branch_to:
		handle = "escalate"
	result: dict[str, Any] = {
		"id": edge.get("id") or "edge_case",
		"condition": _as_text(condition) or "Unspecified deviation from the happy path.",
		"handle": handle,
	}
	if branch_to:
		result["branch_to"] = _as_text(branch_to)
	return result


def _migrate_doc(doc: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
	extra_keys = set(doc) - {"kind", "min", "max", "freshness_days", "av_required"}
	if extra_keys:
		notes.setdefault("document_detail", {})[str(doc.get("id") or doc.get("kind") or "?")] = {
			key: doc[key] for key in sorted(extra_keys)
		}
	kind = doc.get("kind") or doc.get("id") or doc.get("label") or doc.get("description") or "document"
	result: dict[str, Any] = {"kind": _as_text(kind)}
	for key in ("min", "max", "freshness_days", "av_required"):
		if key in doc and doc[key] is not None:
			result[key] = doc[key]
	if "retention_years" in doc and doc["retention_years"] is not None:
		freshness = result.get("freshness_days")
		if freshness is None:
			result["freshness_days"] = int(doc["retention_years"]) * 365
	return result


def _migrate_approval(approval: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
	extra_keys = set(approval) - {"role", "policy", "n", "tier"}
	if extra_keys:
		notes.setdefault("approval_detail", {})[str(approval.get("id") or approval.get("role") or "?")] = {
			key: approval[key] for key in sorted(extra_keys)
		}
	policy, policy_fields = _map_policy(approval)
	result: dict[str, Any] = {
		"role": _as_text(approval.get("role") or "approver"),
		"policy": policy,
	}
	result.update(policy_fields)
	return result


def _migrate_notification(notif: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
	channel = notif.get("channel")
	mapped = _map_channel(channel)
	if channel != mapped:
		notes.setdefault("notification_detail", []).append({
			"trigger": notif.get("trigger"),
			"original_channel": channel,
			"mapped_channel": mapped,
		})
	return {
		"trigger": _as_text(notif.get("trigger") or "state_enter"),
		"channel": mapped,
		"audience": _as_text(notif.get("audience") or "operator"),
	}


def _migrate_sla(raw: Any, notes: dict[str, Any]) -> dict[str, Any] | None:
	if raw is None:
		return None
	if not isinstance(raw, dict):
		notes["sla_detail"] = raw
		return None
	extra = {k: v for k, v in raw.items() if k not in {"warn_pct", "breach_seconds"}}
	if extra:
		notes["sla_detail"] = extra
	result = {
		key: raw[key]
		for key in ("warn_pct", "breach_seconds")
		if key in raw and raw[key] is not None
	}
	return result or None


def migrate_jtbd(raw: dict[str, Any]) -> dict[str, Any]:
	"""Map one authored JTBD descriptor onto the canonical ``JtbdSpec`` shape."""
	assert isinstance(raw, dict), "JTBD must be a mapping"
	raw = copy.deepcopy(raw)
	original_id = str(raw.get("id", ""))
	notes: dict[str, Any] = {}
	result: dict[str, Any] = {}
	if original_id != normalize_id(original_id):
		notes["original_id"] = original_id
		result["id"] = normalize_id(original_id)

	for key, value in raw.items():
		if key in _SPEC_TOP_KEYS:
			result[key] = copy.deepcopy(value)
		else:
			notes.setdefault("legacy", {})[key] = copy.deepcopy(value)
	result["id"] = normalize_id(original_id)

	existing_annotations = raw.get("annotations")
	stages = raw.get("stages")
	if stages is None and isinstance(existing_annotations, dict):
		stages = existing_annotations.get("stages")
	if stages is None:
		stages = [{"name": name} for name in CANONICAL_STAGES]
	notes["stages"] = stages
	result.pop("stages", None)

	actor = dict(raw.get("actor") or {})
	capacity = actor.pop("capacity", None)
	if capacity is not None:
		notes["actor_capacity"] = capacity
	for key in set(actor) - {"role", "external"}:
		notes.setdefault("legacy", {})[f"actor.{key}"] = actor.pop(key)
	result["actor"] = actor

	result["success_criteria"] = _as_str_list(result.get("success_criteria"))
	result["metrics"] = _as_str_list(result.get("metrics"))
	result["requires"] = [normalize_id(value) for value in _as_str_list(result.get("requires"))]

	result["data_capture"] = [
		_migrate_field(field, notes) for field in (raw.get("data_capture") or [])
	]
	result["edge_cases"] = [
		_migrate_edge(edge, notes) for edge in (raw.get("edge_cases") or [])
	]
	result["documents_required"] = [
		_migrate_doc(doc, notes) for doc in (raw.get("documents_required") or [])
	]
	result["approvals"] = [
		_migrate_approval(approval, notes) for approval in (raw.get("approvals") or [])
	]
	result["notifications"] = [
		_migrate_notification(notif, notes) for notif in (raw.get("notifications") or [])
	]
	result["sla"] = _migrate_sla(raw.get("sla"), notes)

	compliance_raw = _as_str_list(raw.get("compliance"))
	sensitivity_raw = _as_str_list(raw.get("data_sensitivity"))
	if compliance_raw:
		notes["compliance_detail"] = compliance_raw
		mapped = []
		for value in compliance_raw:
			candidate = value if value in STANDARD_COMPLIANCE_REGIMES else map_compliance(value)
			if candidate not in mapped:
				mapped.append(candidate)
		result["compliance"] = mapped
	if sensitivity_raw:
		notes["data_sensitivity_detail"] = sensitivity_raw
		mapped_s = []
		for value in sensitivity_raw:
			candidate = value if value in STANDARD_DATA_SENSITIVITY_TAGS else _map_sensitivity(value)
			if candidate not in mapped_s:
				mapped_s.append(candidate)
		result["data_sensitivity"] = mapped_s

	result["annotations"] = {**dict(raw.get("annotations") or {}), **notes}
	return result


def migrate_bundle(raw: dict[str, Any]) -> dict[str, Any]:
	"""Map one authored bundle onto the canonical ``JtbdBundle`` shape."""
	assert isinstance(raw, dict), "bundle must be a mapping"
	assert "jtbds" in raw, "bundle must contain jtbds"
	project_raw = dict(raw.get("project") or {})
	project_notes = {
		key: copy.deepcopy(value)
		for key, value in project_raw.items()
		if key not in _PROJECT_KEYS
	}
	project = {
		key: copy.deepcopy(value)
		for key, value in project_raw.items()
		if key in _PROJECT_KEYS
	}
	if "compliance" in project:
		project["compliance"] = [
			value if value in STANDARD_COMPLIANCE_REGIMES else map_compliance(value)
			for value in _as_str_list(project["compliance"])
		]
	if "data_sensitivity" in project:
		project["data_sensitivity"] = [
			value if value in STANDARD_DATA_SENSITIVITY_TAGS else _map_sensitivity(value)
			for value in _as_str_list(project["data_sensitivity"])
		]
	if project_notes:
		project["annotations"] = {**dict(project.get("annotations") or {}), **project_notes}

	shared_raw = dict(raw.get("shared") or {})
	shared = {
		key: copy.deepcopy(value)
		for key, value in shared_raw.items()
		if key in _SHARED_KEYS
	}
	shared_notes = {key: value for key, value in shared_raw.items() if key not in _SHARED_KEYS}
	if shared_notes:
		shared.setdefault("entities", []).append({"kind": "legacy", "detail": shared_notes})

	migrated = [migrate_jtbd(jtbd) for jtbd in raw["jtbds"]]
	id_map = {
		str(original.get("id")): result["id"]
		for original, result in zip(raw["jtbds"], migrated)
		if str(original.get("id")) != result["id"]
	}
	if id_map:
		for jtbd in migrated:
			jtbd["requires"] = [id_map.get(value, value) for value in jtbd.get("requires", [])]
			for stage in jtbd["annotations"].get("stages", []):
				if stage.get("handled_by") in id_map:
					stage["handled_by"] = id_map[stage["handled_by"]]

	return {
		"project": project,
		"shared": shared,
		"jtbds": migrated,
	}


__all__ = [
	"CANONICAL_CHANNELS",
	"CANONICAL_HANDLES",
	"CANONICAL_POLICIES",
	"CANONICAL_STAGES",
	"map_compliance",
	"migrate_bundle",
	"migrate_jtbd",
]
