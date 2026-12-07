"""U02-U05: co-signature, compliance, webhook, policy and task_kind gates."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from flowforge.dsl.workflow_def import Gate
from flowforge.engine.gates import GateNotSatisfiedError, evaluate_gate
from flowforge.engine.signatures import EvidenceError, record_compliance_evidence, record_signature
from flowforge.ports.types import Principal, Scope

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat()


class _Rbac:
    async def has_permission(self, principal, permission, scope):
        return True


class _Audit:
    def __init__(self):
        self.events = []

    async def record(self, event):
        self.events.append(event)
        return event.kind


class _Docs:
    def __init__(self, docs):
        self.docs = docs

    async def list_for_subject(self, subject_id, kinds=None):
        return self.docs


class _Webhook:
    def __init__(self, result=True, *, delay=0.0, raises=False):
        self.result = result
        self.delay = delay
        self.raises = raises
        self.calls = []

    async def check(self, *, url, method, headers, body, context):
        self.calls.append(body)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raises:
            raise RuntimeError("boom")
        return self.result


class _Cfg:
    def __init__(self, *, webhook=None):
        self.rbac = _Rbac()
        self.audit = _Audit()
        self.documents = None
        self.webhook = webhook


PRINCIPAL = Principal(user_id="ada", roles=("reviewer",))


def _ctx(**context):
    return {"context": context, "state": "review", "event": "approve"}


async def test_cosignature_gate():
    cfg = _Cfg()
    gate = Gate(kind="co_signature", signers=["ada", "bob"])
    await evaluate_gate(
        Gate(kind="co_signature", signers=["ada"]), defn=None,
        eval_ctx=_ctx(__signatures__={"ada": {
            "signed_by": "ada", "at": NOW, "kind": "co_signature",
        }}), config=cfg, principal=PRINCIPAL, tenant_id="t1",
    )
    cases = [
        (gate, _ctx(__signatures__={"ada": {
            "signed_by": "ada", "at": NOW, "kind": "co_signature",
        }}), "missing:bob"),
        (gate, _ctx(__signatures__={"bob": {
            "signed_by": "bob", "at": NOW, "kind": "other",
        }}), "missing:ada,bob"),
        (gate, _ctx(__signatures__={"ada": {
            "signed_by": "ada", "at": "not-a-date", "kind": "co_signature",
        }}), "missing:ada,bob"),
    ]
    for g, eval_ctx, expected in cases:
        with pytest.raises(GateNotSatisfiedError, match=expected):
            await evaluate_gate(g, defn=None, eval_ctx=eval_ctx, config=cfg,
                                principal=PRINCIPAL, tenant_id="t1")
    with pytest.raises(GateNotSatisfiedError, match="no signers declared"):
        await evaluate_gate(Gate(kind="co_signature"), defn=None, eval_ctx=_ctx(),
                            config=cfg, principal=PRINCIPAL, tenant_id="t1")


async def test_compliance_gate():
    cfg = _Cfg()
    record = {"regime": "HIPAA", "verified_at": NOW, "verified_by": "ada"}
    await evaluate_gate(
        Gate(kind="compliance", regime="HIPAA"), defn=None,
        eval_ctx=_ctx(__compliance__={"HIPAA": record}),
        config=cfg, principal=PRINCIPAL, tenant_id="t1",
    )
    with pytest.raises(GateNotSatisfiedError, match="unknown compliance regime"):
        await evaluate_gate(Gate(kind="compliance", regime="NOPE"), defn=None,
                            eval_ctx=_ctx(), config=cfg, principal=PRINCIPAL, tenant_id="t1")
    bad_cases = [
        _ctx(),
        _ctx(__compliance__={"HIPAA": {**record, "regime": "SOC2"}}),
        _ctx(__compliance__={"HIPAA": {**record, "verified_by": ""}}),
        _ctx(__compliance__={"HIPAA": {**record, "verified_at": "bad"}}),
    ]
    for eval_ctx in bad_cases:
        with pytest.raises(GateNotSatisfiedError, match="missing evidence"):
            await evaluate_gate(Gate(kind="compliance", regime="HIPAA"), defn=None,
                                eval_ctx=eval_ctx, config=cfg,
                                principal=PRINCIPAL, tenant_id="t1")


async def test_custom_webhook_gate():
    port = _Webhook()
    cfg = _Cfg(webhook=port)
    gate = Gate(kind="custom_webhook", url="https://policy.example/check",
                projection_paths=["claim.amount"], timeout_seconds=1)
    await evaluate_gate(gate, defn=None, eval_ctx=_ctx(claim={"amount": 10}),
                        config=cfg, principal=PRINCIPAL, tenant_id="t1")
    assert port.calls[0]["claim.amount"] == 10
    assert port.calls[0]["state"] == "review"

    with pytest.raises(GateNotSatisfiedError, match="must be https"):
        await evaluate_gate(Gate(kind="custom_webhook", url="http://x"), defn=None,
                            eval_ctx=_ctx(), config=cfg, principal=PRINCIPAL, tenant_id="t1")
    with pytest.raises(GateNotSatisfiedError, match="not configured"):
        await evaluate_gate(gate, defn=None, eval_ctx=_ctx(), config=_Cfg(),
                            principal=PRINCIPAL, tenant_id="t1")
    for bad in (_Webhook(result=False), _Webhook(raises=True)):
        with pytest.raises(GateNotSatisfiedError, match="webhook check failed|denied"):
            await evaluate_gate(Gate(kind="custom_webhook", url="https://x", timeout_seconds=1),
                                defn=None, eval_ctx=_ctx(), config=_Cfg(webhook=bad),
                                principal=PRINCIPAL, tenant_id="t1")


async def test_approval_policies():
    cfg = _Cfg()
    approvals = {"a": {"actor": "ada", "tier": 1}, "b": {"actor": "bob", "tier": 2}}
    cases = [
        (Gate(kind="approval", policy="2_of_2"), approvals, None),
        (Gate(kind="approval", policy="n_of_m", n=2, m=3), approvals, None),
        (Gate(kind="approval", policy="authority_tier", tier=2), approvals, None),
        (Gate(kind="approval", policy="2_of_2"), {"a": approvals["a"]}, "two distinct"),
        (Gate(kind="approval", policy="n_of_m", n=3), approvals, "needs 3"),
        (Gate(kind="approval", policy="authority_tier", tier=3), approvals, "tier >= 3"),
        (Gate(kind="approval", policy="bogus"), approvals, "unknown approval policy"),
    ]
    for gate, values, expected in cases:
        eval_ctx = _ctx(__approvals__=values)
        if expected is None:
            await evaluate_gate(gate, defn=None, eval_ctx=eval_ctx,
                                config=cfg, principal=PRINCIPAL, tenant_id="t1")
        else:
            with pytest.raises(GateNotSatisfiedError, match=expected):
                await evaluate_gate(gate, defn=None, eval_ctx=eval_ctx,
                                    config=cfg, principal=PRINCIPAL, tenant_id="t1")
    with pytest.raises(GateNotSatisfiedError, match="must be an object"):
        await evaluate_gate(Gate(kind="approval", policy="1_of_1"), defn=None,
                            eval_ctx=_ctx(__approvals__=[]), config=cfg,
                            principal=PRINCIPAL, tenant_id="t1")


async def test_documents_task_kind_filter():
    cfg = _Cfg()
    cfg.documents = _Docs([
        {"id": "d1", "status": "complete", "task_kind": "claim"},
        {"id": "d2", "status": "pending", "task_kind": "permit"},
    ])
    await evaluate_gate(Gate(kind="documents_complete", subject_kind="s",
                             task_kind="claim", subject_id="i1"),
                        defn=None, eval_ctx=_ctx(), config=cfg,
                        principal=PRINCIPAL, tenant_id="t1", instance_id="i1")
    cfg.documents = _Docs([{"id": "d2", "status": "pending", "task_kind": "permit"}])
    with pytest.raises(GateNotSatisfiedError):
        await evaluate_gate(Gate(kind="documents_complete", subject_kind="s",
                                 task_kind="claim", subject_id="i1"),
                            defn=None, eval_ctx=_ctx(), config=cfg,
                            principal=PRINCIPAL, tenant_id="t1", instance_id="i1")


async def test_evidence_writers():
    cfg = _Cfg()
    instance = type("I", (), {"id": "i1", "tenant_id": "t1", "context": {}, "history": []})()
    signature = await record_signature(
        instance, signer="ada", kind="co_signature", principal=PRINCIPAL,
        config=cfg, tenant_id="t1", now=datetime.fromisoformat(NOW),
    )
    assert signature["at"] == NOW
    evidence = await record_compliance_evidence(
        instance, regime="HIPAA", evidence_key="hipaa", verified_by="ada",
        principal=PRINCIPAL, config=cfg, tenant_id="t1",
        now=datetime.fromisoformat(NOW),
    )
    assert evidence["verified_by"] == "ada"
    assert len(cfg.audit.events) == 2

    with pytest.raises(EvidenceError, match="authenticated principal"):
        await record_signature(instance, signer="ada", kind="co_signature",
                               principal=None, config=cfg, tenant_id="t1")
    no_rbac = _Cfg()
    no_rbac.rbac = None
    with pytest.raises(EvidenceError, match="rbac port"):
        await record_signature(instance, signer="ada", kind="co_signature",
                               principal=PRINCIPAL, config=no_rbac, tenant_id="t1")
    with pytest.raises(EvidenceError, match="no user id"):
        await record_signature(instance, signer="ada", kind="co_signature",
                               principal=Principal(user_id=""), config=cfg, tenant_id="t1")
    with pytest.raises(EvidenceError, match="cannot sign as"):
        await record_signature(instance, signer="bob", kind="co_signature",
                               principal=PRINCIPAL, config=cfg, tenant_id="t1")
    with pytest.raises(EvidenceError, match="cannot sign as"):
        await record_signature(instance, signer="", kind="co_signature",
                               principal=PRINCIPAL, config=cfg, tenant_id="t1")
    with pytest.raises(EvidenceError, match="non-empty"):
        await record_compliance_evidence(
            instance, regime="", evidence_key="x", verified_by="ada",
            principal=PRINCIPAL, config=cfg, tenant_id="t1",
        )
    with pytest.raises(EvidenceError, match="cannot verify as"):
        await record_compliance_evidence(
            instance, regime="HIPAA", evidence_key="x", verified_by="bob",
            principal=PRINCIPAL, config=cfg, tenant_id="t1",
        )


async def test_scope_construction():
    assert Scope(tenant_id="t1").tenant_id == "t1"


async def test_unsupported_gate_kind_fails_closed():
    from flowforge.engine.gates import UnsupportedGateError

    cfg = _Cfg()
    with pytest.raises(UnsupportedGateError):
        await evaluate_gate(Gate.model_construct(kind="bogus"), defn=None,
                            eval_ctx=_ctx(), config=cfg, principal=PRINCIPAL,
                            tenant_id="t1")


async def test_signature_kind_required():
    cfg = _Cfg()
    instance = type("I", (), {"id": "i1", "tenant_id": "t1", "context": {}, "history": []})()
    with pytest.raises(EvidenceError, match="non-empty"):
        await record_signature(instance, signer="ada", kind="",
                               principal=PRINCIPAL, config=cfg, tenant_id="t1")


async def test_validator_gate_field_checks():
    from flowforge.compiler.validator import validate
    from flowforge.dsl import WorkflowDef

    document = {
        "key": "v", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "manual_review"},
                   {"name": "b", "kind": "terminal_success"}],
        "transitions": [{
            "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
            "gates": [
                {"kind": "co_signature"},
                {"kind": "compliance", "regime": "NOPE"},
                {"kind": "custom_webhook", "url": "http://x", "timeout_seconds": 0},
                {"kind": "permission", "permission": "p", "policy": "1_of_1"},
                {"kind": "permission", "permission": "q", "task_kind": "claim"},
                {"kind": "co_signature"},
                {"kind": "custom_webhook", "url": "https://x", "timeout_seconds": 99},
            ],
        }],
    }
    wd = WorkflowDef.model_validate(document)
    object.__setattr__(wd.transitions[0].gates[0], "kind", "bogus")
    report = validate(wd)
    joined = " | ".join(report.errors)
    for expected in (
        "not enforced by the engine", "co_signature requires signers",
        "unknown compliance regime", "webhook url must be https",
        "webhook timeout must be 1..30", "policy only valid on approval gates",
        "task_kind only valid on documents_complete gates",
    ):
        assert expected in joined


async def test_webhook_port_protocol_and_fake():
    from flowforge.ports.webhook import WebhookPort
    from flowforge.testing.port_fakes import FakeWebhookPort

    port = FakeWebhookPort(result=True)
    assert isinstance(port, WebhookPort)
    assert await port.check(
        url="https://x", method="POST", headers={}, body={}, context={},
    ) is True
