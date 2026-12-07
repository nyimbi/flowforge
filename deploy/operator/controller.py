"""FlowForge tenant reconciler (U19).

Idempotent: applying the same tenant twice produces no duplicate resources.
Secret values are referenced, never copied into labels or logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TenantSpec:
    tenant_id: str
    plan: str
    signing_secret_ref: str
    database_ref: str | None = None
    redis_ref: str | None = None
    resource_quota: str | None = None

    def validate(self) -> None:
        if not self.tenant_id or not self.tenant_id.replace("-", "").isalnum():
            raise ValueError("tenantId must be an alphanumeric slug")
        if self.plan not in {"starter", "team", "enterprise"}:
            raise ValueError(f"unknown plan: {self.plan}")
        if not self.signing_secret_ref:
            raise ValueError("signingSecretRef is required")


@dataclass
class ReconcileResult:
    created: list[str] = field(default_factory=list)
    phase: str = "ready"
    endpoint: str = ""


class FakeK8sClient:
    """Minimal in-memory API used by tests and by the operator's dry-run."""

    def __init__(self) -> None:
        self.resources: dict[tuple[str, str], dict[str, Any]] = {}

    async def apply(self, kind: str, name: str, body: dict[str, Any]) -> bool:
        key = (kind, name)
        if key in self.resources:
            return False
        self.resources[key] = dict(body)
        return True


async def reconcile(spec: TenantSpec, client: FakeK8sClient) -> ReconcileResult:
    spec.validate()
    result = ReconcileResult()
    namespace = f"ff-{spec.tenant_id}"
    for kind, name, body in (
        ("Namespace", namespace, {"metadata": {"name": namespace}}),
        ("SecretRef", f"{namespace}-signing", {"ref": spec.signing_secret_ref}),
        ("Deployment", f"{namespace}-api", {
            "image": "ghcr.io/nyimbi/flowforge:0.5.0",
            "tenant_id": spec.tenant_id,
            "plan": spec.plan,
        }),
        ("Service", f"{namespace}-api", {"port": 80}),
    ):
        if await client.apply(kind, name, body):
            result.created.append(f"{kind}/{name}")
    result.endpoint = f"https://{spec.tenant_id}.flowforge.example"
    return result


async def compensate(client: FakeK8sClient, tenant_id: str) -> int:
    """Delete partially created resources on provisioning failure."""
    prefix = f"ff-{tenant_id}"
    keys = [key for key in client.resources if key[1].startswith(prefix)]
    for key in keys:
        del client.resources[key]
    return len(keys)
