"""U7-6: review gate end to end against real Postgres and M2 task tables."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.dsl import WorkflowDef
from flowforge.dsl.workflow_def import AiCallSpec
from flowforge.ports.ai import AiRequest, AiResult, AiUsage
from flowforge.engine import fire, new_instance

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")

SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "number"},
        "approved": {"type": "boolean"},
        "decision": {"type": "string", "enum": ["yes", "no"]},
        "when": {"type": "string", "format": "date"},
        "note": {"type": "string"},
    },
    "required": ["score"],
}


def _wd() -> WorkflowDef:
    return WorkflowDef.model_validate({
        "key": "d", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "automatic"},
            {"name": "review", "kind": "ai_call", "ai": {
                "prompt_template": "Score the claim", "inputs": {},
                "output_schema": SCHEMA, "review": True,
            }},
            {"name": "approved", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t0", "from_state": "start", "to_state": "review", "event": "begin"},
            {"id": "t1", "from_state": "review", "to_state": "approved", "event": "approve"},
        ],
    })


class Settings:
    async def get(self, key):
        from flowforge_ai.worker import tenant_key

        values = {
            "enabled": True,
            "model_allow_list": ["claude-sonnet-5-5"],
            "pricing": {"claude-sonnet-5-5": {"input_per_mtok": 1, "output_per_mtok": 1}},
            "budget_usd_month": 100,
            "redact_paths": [],
        }
        for name, value in values.items():
            if key in (name, tenant_key("t1", name)):
                return value
        return None


class Ai:
    def __init__(self):
        self.calls: list[AiRequest] = []

    async def complete(self, request: AiRequest) -> AiResult:
        self.calls.append(request)
        return AiResult(
            text='{"score": 0.8, "approved": true, "decision": "yes", "when": "2026-12-06", "note": "ok"}',
            usage=AiUsage(input_tokens=10, output_tokens=10),
            model=request.model,
        )


class Rbac:
    async def list_principals_with(self, *, permission, scope):
        from flowforge.ports.types import Principal
        return [Principal(user_id="reviewer")]

    async def has_permission(self, principal, permission, scope):
        return True


class Audit:
    def __init__(self, sf):
        self.sf = sf

    async def record(self, event):
        async with self.sf() as session:
            await session.execute(text(
                "INSERT INTO audit_events (id, kind, tenant_id, subject_id, payload, occurred_at) "
                "VALUES (:id, :kind, :tenant, :subject, '{}', :at)"
            ), {
                "id": f"{event.kind}:{event.subject_id}", "kind": event.kind,
                "tenant": event.tenant_id, "subject": event.subject_id,
                "at": event.occurred_at,
            })
            await session.commit()
        return event.kind


def _engine(url):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid

    name = f"ff_review_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await admin.dispose()
    return _engine(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", ""))), name


async def _drop(name):
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
        ), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await admin.dispose()


@pytest.fixture
async def db():
    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    async with engine.begin() as conn:
        from flowforge_sqlalchemy import Base
        import flowforge_sqlalchemy.ai_call_models  # register tables in metadata
        import flowforge_sqlalchemy.human_task_models
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text(
            "CREATE TABLE audit_events (id TEXT PRIMARY KEY, kind TEXT, tenant_id TEXT, "
            "subject_id TEXT, payload JSONB, occurred_at TIMESTAMPTZ)"
        ))
        await conn.execute(text(
            "INSERT INTO workflow_instances "
            "(id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at) "
            "VALUES ('i1','t1','d','1','s','review',false,'{}',:now,:now)"
        ), {"now": now})
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sf
    finally:
        await engine.dispose()
        await _drop(name)


@pytest.mark.asyncio
async def test_review_creates_task_and_approve_moves_parent(db):
    from flowforge_ai.call_store import SqlAlchemyAiCallStore
    from flowforge_ai.review import form_spec_from_output_schema, validate_review_values
    from flowforge_ai.worker import handle_ai_call
    from flowforge_sqlalchemy.task_inbox import (
        SqlAlchemyTaskInbox,
        handle_human_task_create,
    )

    store = SqlAlchemyAiCallStore(db)
    body = {
        "tenant_id": "t1", "instance_id": "i1", "def_key": "d",
        "state": "review", "seq": 1, "model": "claude-sonnet-5-5",
        "call_id": "c1", "prompt_template": "Score {{claim}}",
        "values": {"claim": "C-1"}, "max_tokens": 100, "max_cost_usd": 1,
        "retries": 0, "review": True, "output_schema": SCHEMA,
    }
    result = await handle_ai_call(
        SimpleNamespace(body=body), ai=Ai(), settings=Settings(), db=store,
    )
    assert result["status"] == "awaiting_review"
    assert result["event"] == "wf.human_task.create"

    async with db() as session:
        envelope = (await session.execute(text(
            "SELECT body, tenant_id FROM outbox WHERE kind = 'wf.human_task.create'"
        ))).mappings().one()
    env = SimpleNamespace(body=envelope["body"], tenant_id=envelope["tenant_id"])
    assert env.body["allowed_events"] == ["approve", "reject"]
    assert env.body["state"] == "review"

    inbox = SqlAlchemyTaskInbox(db, rbac=Rbac(), audit=Audit(db))
    task_id = await handle_human_task_create(
        env, inbox=inbox, rbac=Rbac(), now=datetime.now(timezone.utc),
    )
    claimed = await inbox.claim(
        task_id=task_id, tenant_id="t1", principal_id="reviewer",
        expected_version=1, now=datetime.now(timezone.utc),
    )
    assert claimed.status == "claimed"

    spec = form_spec_from_output_schema(SCHEMA, spec_id="ai-review")
    kinds = {field.id: field.kind for field in spec.fields}
    assert kinds == {
        "score": "number", "approved": "boolean", "decision": "enum",
        "when": "date", "note": "text",
    }
    values = {
        "score": 0.9, "approved": True, "decision": "yes",
        "when": "2026-12-06", "note": "looks good",
    }
    assert validate_review_values(spec, values) == []
    assert validate_review_values(spec, {"decision": "maybe"}) != []

    completed = await inbox.complete(
        task_id=task_id, tenant_id="t1", principal_id="reviewer",
        decision="approve", values=values, now=datetime.now(timezone.utc),
    )
    assert completed.status == "completed"

    wd = _wd()
    inst = new_instance(wd, instance_id="i1")
    inst.state = "review"
    fired = await fire(wd, inst, "approve", tenant_id="t1")
    assert fired.instance.state == "approved"


@pytest.mark.asyncio
async def test_review_bad_type_canary():
    """The U7-1 rule is load-bearing: the JSON Schema itself is valid."""
    from jsonschema import Draft202012Validator

    schema = {"type": "object", "properties": {"items": {"type": "array"}}}
    Draft202012Validator.check_schema(schema)
    with pytest.raises(ValidationError, match="review requires string, number, boolean, enum, or date fields"):
        AiCallSpec.model_validate({
            "prompt_template": "x", "inputs": {}, "output_schema": schema,
            "review": True,
        })


@pytest.mark.asyncio
async def test_form_spec_from_schema_minimal():
    from flowforge_ai.review import form_spec_from_output_schema, validate_review_values

    spec = form_spec_from_output_schema(
        {"type": "object", "properties": {"x": {"type": "object"}, "bad": "not-a-dict"}},
        spec_id="m",
    )
    assert spec.fields == []
    assert validate_review_values(spec, {}) == []

    typed = form_spec_from_output_schema(
        {"type": "object", "properties": {
            "n": {"type": "number"}, "b": {"type": "boolean"},
        }},
        spec_id="typed",
    )
    errors = validate_review_values(typed, {"n": "x", "b": "y"})
    assert errors == ["type:n", "type:b"]
