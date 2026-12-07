"""Forward migration of authored JTBD libraries to the canonical spec."""

from __future__ import annotations

from pydantic import ValidationError

from flowforge_jtbd.dsl.migrate import (
    CANONICAL_STAGES,
    map_compliance,
    migrate_bundle,
    migrate_jtbd,
    normalize_id,
)
from flowforge_jtbd.dsl.spec import JtbdBundle, JtbdSpec


def _jtbd(**extra):
    base = {
        "id": "claim_intake",
        "actor": {"role": "adjuster", "external": False, "capacity": "approver"},
        "situation": "s",
        "motivation": "m",
        "outcome": "o",
        "success_criteria": ["done"],
    }
    base.update(extra)
    return base


def test_normalize_id():
    assert normalize_id("run_DR_drill") == "run_dr_drill"
    assert normalize_id("create_PO") == "create_po"
    assert normalize_id("---") == "jtbd"
    assert normalize_id("9lives") == "jtbd_9lives"
    assert normalize_id("already_ok") == "already_ok"


def test_map_compliance_buckets():
    assert map_compliance("GDPR Art 6") == "GDPR"
    assert map_compliance("CCPA/CPRA") == "CCPA"
    assert map_compliance("HIPAA privacy rule") == "HIPAA"
    assert map_compliance("PCI DSS 4.0") == "PCI-DSS"
    assert map_compliance("ISO 27001 annex") == "ISO27001"
    assert map_compliance("SOC 2 type II") == "SOC2"
    assert map_compliance("NIST 800-53") == "NIST-800-53"
    assert map_compliance("SOX 404") == "SOX"
    assert map_compliance("NAIC SSAP 55") == "SOX"


def test_minimal_migration_is_canonical():
    result = migrate_jtbd(_jtbd())
    spec = JtbdSpec.model_validate(result)
    assert spec.id == "claim_intake"
    assert spec.actor.external is False
    assert spec.success_criteria == ["done"]
    assert spec.annotations["actor_capacity"] == "approver"
    assert spec.annotations["stages"] == [{"name": n} for n in CANONICAL_STAGES]


def test_field_aliases_and_pii_default():
    result = migrate_jtbd(_jtbd(data_capture=[
        {"id": "homepage", "kind": "url", "label": "Homepage"},
        {"id": "ssn", "kind": "text", "label": "SSN", "sensitivity": "financial"},
        {"id": "flag", "kind": "bool", "label": "Flag", "pii": False},
        {"id": "qty", "kind": "integer", "label": "Qty", "pii": False},
        {"id": "notes", "kind": "list", "label": "Notes"},
        {"id": "ref", "kind": "identifier"},
        {"id": "code", "kind": "code"},
    ]))
    spec = JtbdSpec.model_validate(result)
    kinds = [field.kind for field in spec.data_capture]
    assert kinds == [
        "text", "text", "boolean", "number", "text", "text", "text",
    ]
    assert spec.data_capture[0].pii is False
    assert spec.data_capture[1].pii is True
    assert spec.data_capture[1].sensitivity == ["PII"]
    assert spec.annotations["field_kind_detail"]["homepage"] == "url"
    assert spec.annotations["sensitivity_detail"]["ssn"] == ["financial"]


def test_field_validation_and_options_are_preserved():
    result = migrate_jtbd(_jtbd(data_capture=[
        {"id": "coverage", "kind": "enum", "pii": False, "options": ["a", "b"]},
        {"id": "diag", "kind": "code", "pii": False,
         "code_system": "ICD-10", "description": "diagnosis"},
    ]))
    spec = JtbdSpec.model_validate(result)
    assert spec.data_capture[0].validation["options"] == ["a", "b"]
    assert spec.data_capture[1].validation["code_system"] == "ICD-10"
    assert spec.annotations["field_kind_detail"]["diag"] == "code"


def test_edge_cases_map_handles_and_preserve_detail():
    result = migrate_jtbd(_jtbd(edge_cases=[
        {"id": "a", "condition": "timeout", "handle": "reject"},
        {"id": "b", "description": "route to specialist", "action": "branch",
         "branch_to": "specialist"},
        {"id": "c", "description": "retry", "handling": "loop"},
        {"id": "d", "description": "refund", "severity": "high"},
        {"id": "e", "condition": "x", "handle": "branch", "branch_to": "other"},
        {"id": "f", "condition": "branch without target"},
    ]))
    spec = JtbdSpec.model_validate(result)
    assert [e.handle for e in spec.edge_cases] == [
        "reject", "branch", "loop", "compensate", "branch", "escalate",
    ]
    assert spec.edge_cases[1].branch_to == "specialist"
    assert spec.edge_cases[4].branch_to == "other"
    assert spec.annotations["edge_case_detail"]["b"]["description"]


def test_documents_required_mapping():
    result = migrate_jtbd(_jtbd(documents_required=[
        {"id": "memo", "description": "memo", "retention_years": 7},
        {"kind": "w9", "min": 2, "max": 3, "freshness_days": 30, "av_required": False,
         "statute": "IRS 6041"},
        {"label": "signed release"},
    ]))
    spec = JtbdSpec.model_validate(result)
    assert spec.documents_required[0].kind == "memo"
    assert spec.documents_required[0].freshness_days == 2555
    assert spec.documents_required[1].min == 2
    assert spec.documents_required[2].kind == "signed release"
    assert spec.annotations["document_detail"]["w9"]["statute"] == "IRS 6041"


def test_approvals_mapping_and_tier_defaults():
    result = migrate_jtbd(_jtbd(approvals=[
        {"role": "adjuster", "policy": "1_of_1"},
        {"role": "manager", "policy": "authority_tier"},
        {"role": "manager", "policy": "authority_tier", "tier": 3},
        {"role": "manager", "policy": "n_of_m"},
        {"role": "officer", "policy": "n_of_m", "n": 3},
        {"id": "a1", "role": "supervisor", "when": "amount > 100", "rationale": "limit"},
        {"role": "clerk", "description": "routine"},
    ]))
    spec = JtbdSpec.model_validate(result)
    assert [a.policy for a in spec.approvals] == [
        "1_of_1", "authority_tier", "authority_tier", "n_of_m",
        "n_of_m", "authority_tier", "1_of_1",
    ]
    assert spec.approvals[1].tier == 2
    assert spec.approvals[2].tier == 3
    assert spec.approvals[3].n == 2
    assert spec.approvals[4].n == 3
    assert spec.annotations["approval_detail"]["a1"]["when"] == "amount > 100"


def test_notifications_channels_are_mapped_and_originals_kept():
    result = migrate_jtbd(_jtbd(notifications=[
        {"trigger": "state_enter", "channel": "email", "audience": "user"},
        {"trigger": "recovery_received", "channel": "certified_mail", "audience": "user"},
        {"trigger": "state_exit", "channel": "edi_834", "audience": "payer"},
        {"trigger": "sla_warn", "channel": "portal", "audience": "user"},
        {"trigger": "approved", "channel": "carrier_pigeon", "audience": "user"},
    ]))
    spec = JtbdSpec.model_validate(result)
    assert [n.channel for n in spec.notifications] == [
        "email", "mail", "webhook", "in_app", "email",
    ]
    assert spec.notifications[1].trigger == "recovery_received"
    assert spec.annotations["notification_detail"][0]["original_channel"] == "certified_mail"


def test_sla_compliance_sensitivity_and_legacy_detail():
    result = migrate_jtbd(_jtbd(
        sla={"warn_pct": 80, "breach_seconds": 3600, "coverage_days": 30},
        compliance=["GDPR", "NAIC SSAP 55", "HIPAA"],
        data_sensitivity=["PII", "confidential_business", "PHI"],
        domain="insurance",
        subdomain="claims",
        signoff={"signer": "sme"},
        stages=[{"name": "discover"}, {"name": "audit", "handled_by": "other"}],
    ))
    spec = JtbdSpec.model_validate(result)
    assert spec.sla.warn_pct == 80
    assert spec.sla.breach_seconds == 3600
    assert spec.compliance == ["GDPR", "SOX", "HIPAA"]
    assert spec.data_sensitivity == ["PII", "regulated", "PHI"]
    assert spec.annotations["sla_detail"] == {"coverage_days": 30}
    assert spec.annotations["compliance_detail"] == ["GDPR", "NAIC SSAP 55", "HIPAA"]
    assert spec.annotations["legacy"]["domain"] == "insurance"
    assert spec.annotations["stages"][1]["handled_by"] == "other"
    assert "subdomain" in spec.annotations["legacy"]


def test_sla_str_and_missing_sensitivity():
    result = migrate_jtbd(_jtbd(sla="30 days"))
    spec = JtbdSpec.model_validate(result)
    assert spec.sla is None
    assert spec.annotations["sla_detail"] == "30 days"
    assert spec.data_sensitivity == []


def test_bundle_migration_normalizes_ids_and_references():
    bundle = {
        "project": {
            "name": "procurement", "package": "procurement_pkg", "domain": "procurement",
            "compliance": ["NAIC rule"], "data_sensitivity": ["financial"], "legacy_tag": "x",
        },
        "shared": {"roles": ["buyer"], "permissions": ["po.read"], "owner": "team"},
        "jtbds": [
            _jtbd(id="create_PO", requires=["approve_PO"]),
            _jtbd(id="approve_PO", requires=[],
                  stages=[{"name": "audit", "handled_by": "create_PO"}]),
        ],
    }
    result = migrate_bundle(bundle)
    validated = JtbdBundle.model_validate(result)
    assert [j.id for j in validated.jtbds] == ["create_po", "approve_po"]
    assert validated.jtbds[0].requires == ["approve_po"]
    assert validated.jtbds[1].annotations["stages"][0]["handled_by"] == "create_po"
    assert validated.project.compliance == ["SOX"]
    assert validated.project.data_sensitivity == ["PII"]
    assert validated.project.annotations["legacy_tag"] == "x"
    assert validated.shared.entities[0]["detail"]["owner"] == "team"


def test_bundle_rejects_missing_jtbds():
    try:
        migrate_bundle({"project": {}})
    except AssertionError:
        pass
    else:
        raise AssertionError("migrate_bundle must require jtbds")


def test_invalid_id_is_rejected_after_migration():
    raw = _jtbd(id="Bad-ID", actor={"role": "r"})
    result = migrate_jtbd(raw)
    assert result["id"] == "bad_id"
    with __import__("pytest").raises(ValidationError):
        JtbdSpec.model_validate({**result, "id": "Bad-ID"})


def test_remaining_mapping_branches():
    from flowforge_jtbd.dsl.migrate import (
        _as_str_list,
        _map_channel,
        _map_handle,
        _map_policy,
        _map_sensitivity,
    )

    assert _as_str_list(7) == ["7"]
    assert _as_str_list(None) == []
    assert _map_sensitivity("health record") == "PHI"
    assert _map_sensitivity("card number") == "PCI"
    assert _map_sensitivity("password vault") == "secrets"
    assert _map_channel("sms text") == "sms"
    assert _map_channel("slack DM") == "slack"
    assert _map_handle({"description": "deny request"}) == "reject"
    assert _map_handle({"description": "something unusual"}) == "escalate"
    assert _map_policy({"role": "dual approver"})[0] == "2_of_2"
    assert _map_policy({"role": "committee review"})[0] == "n_of_m"


def test_duplicate_mappings_and_document_fallbacks():
    result = migrate_jtbd(_jtbd(
        compliance=["GDPR", "GDPR Art 6"],
        data_sensitivity=["financial", "personal"],
        documents_required=[
            {"id": "a", "description": "alpha", "freshness_days": 10,
             "retention_years": 7, "statute": "s"},
            {"description": "beta only"},
            {},
        ],
        actor={"role": "r", "tier": 3, "capacity": "operator"},
        data_capture=[{
            "id": "dup", "kind": "text", "pii": True,
            "sensitivity": ["financial", "personal"],
        }],
        metrics=42,
    ))
    spec = JtbdSpec.model_validate(result)
    assert spec.compliance == ["GDPR"]
    assert spec.data_sensitivity == ["PII"]
    assert spec.metrics == ["42"]
    assert spec.documents_required[0].freshness_days == 10
    assert spec.documents_required[1].kind == "beta only"
    assert spec.documents_required[2].kind == "document"
    assert spec.annotations["legacy"]["actor.tier"] == 3
