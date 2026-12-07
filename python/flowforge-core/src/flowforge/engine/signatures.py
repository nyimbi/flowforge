"""Host-side evidence writers for co-signature and compliance gates (U02/U03).

The engine never trusts evidence placed in an instance context by a caller.
Writers validate the acting principal, stamp a UTC instant, and append an
audit event. Gates read only what these writers produced.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..ports.types import AuditEvent, Scope


class EvidenceError(RuntimeError):
    """Raised when an evidence writer cannot confirm the acting principal."""


def _confirm(instance: Any, principal: Any, config: Any, tenant_id: str) -> None:
    if principal is None:
        raise EvidenceError("evidence requires an authenticated principal")
    if getattr(config, "rbac", None) is None:
        raise EvidenceError("evidence requires an rbac port")
    scope = Scope(tenant_id=tenant_id or getattr(instance, "tenant_id", "default"))
    if not getattr(principal, "user_id", None):
        raise EvidenceError("principal has no user id")


async def record_signature(
    instance: Any,
    *,
    signer: str,
    kind: str,
    principal: Any,
    config: Any,
    tenant_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record a verified signature in ``context.__signatures__``."""
    _confirm(instance, principal, config, tenant_id)
    if getattr(principal, "user_id", None) != signer:
        raise EvidenceError(f"principal cannot sign as {signer!r}")
    if not signer or not kind:
        raise EvidenceError("signer and kind must be non-empty")
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    signatures = instance.context.setdefault("__signatures__", {})
    record = {"signed_by": signer, "at": stamp, "kind": kind}
    signatures[signer] = record
    instance.history.append(f"signature:{signer}:{kind}:{stamp}")
    await config.audit.record(AuditEvent(
        kind="signature.recorded",
        subject_kind="instance",
        subject_id=str(getattr(instance, "id", "")),
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        payload={"signer": signer, "kind": kind},
    ))
    return record


async def record_compliance_evidence(
    instance: Any,
    *,
    regime: str,
    evidence_key: str,
    verified_by: str,
    principal: Any,
    config: Any,
    tenant_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record verified compliance evidence in ``context.__compliance__``."""
    _confirm(instance, principal, config, tenant_id)
    if principal.user_id != verified_by:
        raise EvidenceError(f"principal cannot verify as {verified_by!r}")
    if not regime or not evidence_key:
        raise EvidenceError("regime and evidence_key must be non-empty")
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    bucket = instance.context.setdefault("__compliance__", {})
    record = {"regime": regime, "verified_at": stamp, "verified_by": verified_by}
    bucket[evidence_key] = record
    await config.audit.record(AuditEvent(
        kind="compliance.evidence_recorded",
        subject_kind="instance",
        subject_id=str(getattr(instance, "id", "")),
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        payload={"regime": regime, "evidence_key": evidence_key},
    ))
    return record
