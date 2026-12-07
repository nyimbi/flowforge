"""U19: tenant operator CRD and idempotent reconcile with compensation."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy" / "operator"))
from controller import FakeK8sClient, ReconcileResult, TenantSpec, compensate, reconcile  # noqa: E402


def test_crd_and_saas_values():
    crd = yaml.safe_load((ROOT / "deploy/operator/flowforgetenant-crd.yaml").read_text())
    assert crd["spec"]["names"]["kind"] == "FlowForgeTenant"
    assert {"tenantId", "plan", "signingSecretRef"} <= set(
        crd["spec"]["versions"][0]["schema"]["openAPIV3Schema"]["properties"]["spec"]["required"]
    )
    values = yaml.safe_load((ROOT / "deploy/helm/flowforge/values.saas.yaml").read_text())
    assert values["autoscaling"]["maxReplicas"] == 20
    assert values["billing"]["provider"] == "stripe"


def test_reconcile_idempotent_and_compensation():
    spec = TenantSpec("acme", "team", "secret-ref")
    client = FakeK8sClient()
    first = asyncio.run(reconcile(spec, client))
    second = asyncio.run(reconcile(spec, client))
    assert isinstance(first, ReconcileResult) and isinstance(second, ReconcileResult)
    assert len(first.created) == 4 and second.created == []
    assert first.endpoint.endswith("acme.flowforge.example")
    assert asyncio.run(compensate(client, "acme")) == 4


def test_invalid_specs():
    for spec in (
        TenantSpec("", "team", "ref"),
        TenantSpec("acme", "bogus", "ref"),
        TenantSpec("acme", "team", ""),
    ):
        with pytest.raises(ValueError):
            asyncio.run(reconcile(spec, FakeK8sClient()))
