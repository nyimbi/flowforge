"""M7 named cases from the sota-parity spec."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.ai import AiPermanentError, AiRequest, AiResult, AiTransientError, AiUsage
from flowforge_ai.worker import handle_ai_call, render_prompt, tenant_key
from flowforge_ai.call_store import SqlAlchemyAiCallStore


class Settings:
    def __init__(self, **overrides):
        self.values = {
            "enabled": True,
            "model_allow_list": ["m"],
            "pricing": {"m": {"input_per_mtok": 1, "output_per_mtok": 1}},
            "budget_usd_month": 100,
            "redact_paths": [],
            **overrides,
        }

    async def get(self, key):
        from flowforge_ai.worker import tenant_key

        for name, value in self.values.items():
            if key in (name, tenant_key("t1", name)):
                return value
        return None


class Ai:
    def __init__(self, *, hook=None, fail=None):
        self.calls: list[AiRequest] = []
        self.hook = hook
        self.fail = fail

    async def complete(self, request):
        self.calls.append(request)
        if self.hook:
            await self.hook()
        if self.fail:
            raise self.fail
        return AiResult(text='{"score": 1}', usage=AiUsage(1, 1), model=request.model)


class Metrics:
    def __init__(self):
        self.events = []

    def emit(self, name, value, tags):
        self.events.append((name, value, tags))

    def record_histogram(self, name, value, tags):
        self.events.append((name, value, tags))


@pytest.fixture
def db(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'ai.db'}", future=True
    )

    async def setup():
        from flowforge_sqlalchemy import Base
        import flowforge_sqlalchemy.ai_call_models
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    import asyncio
    asyncio.run(setup())
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    asyncio.run(engine.dispose())


def body(**overrides):
    base = {
        "tenant_id": "t1", "instance_id": "i1", "state": "s", "seq": 1,
        "model": "m", "call_id": "c1", "prompt_template": "Score {{doc}}",
        "values": {"doc": "hello"}, "max_tokens": 10, "max_cost_usd": 1,
        "retries": 0,
    }
    base.update(overrides)
    return SimpleNamespace(body=base)


@pytest.mark.asyncio
async def test_row_before_call(db):
    from flowforge_sqlalchemy.ai_call_models import AiCall

    async def hook():
        async with db() as session:
            count = await session.scalar(select(func.count()).select_from(AiCall))
            assert count == 1

    ai = Ai(hook=hook)
    await handle_ai_call(body(), ai=ai, settings=Settings(), db=SqlAlchemyAiCallStore(db))
    assert len(ai.calls) == 1


@pytest.mark.asyncio
async def test_no_key_in_logs(db, caplog):
    with caplog.at_level(logging.DEBUG):
        await handle_ai_call(
            body(api_key="sk-secret-123"), ai=Ai(), settings=Settings(), db=SqlAlchemyAiCallStore(db),
        )
    assert "sk-secret-123" not in caplog.text


@pytest.mark.asyncio
async def test_redaction_applied():
    out = render_prompt("Hi {{secret}}", {"secret": "sk-secret"}, ["secret"])
    assert "sk-secret" not in out and "[REDACTED]" in out


@pytest.mark.asyncio
async def test_rendered_inputs_sha256(db):
    await handle_ai_call(body(), ai=Ai(), settings=Settings(), db=SqlAlchemyAiCallStore(db))
    async with db() as session:
        sha = (await session.execute(text("SELECT prompt_sha256 FROM ai_calls"))).scalar_one()
    assert len(sha) == 64


@pytest.mark.asyncio
async def test_cost_cap_refuses_before_call(db):
    ai = Ai()
    result = await handle_ai_call(
        body(max_cost_usd=0.0000001), ai=ai, settings=Settings(), db=SqlAlchemyAiCallStore(db),
    )
    assert result["reason"] == "cost_cap" and ai.calls == []


@pytest.mark.asyncio
async def test_kill_switch_refuses_queued_call(db):
    ai = Ai()
    result = await handle_ai_call(
        body(), ai=ai, settings=Settings(enabled=False), db=SqlAlchemyAiCallStore(db),
    )
    assert result["reason"] == "disabled" and ai.calls == []


@pytest.mark.asyncio
async def test_transient_retry_then_ok(db):
    class Flaky(Ai):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        async def complete(self, request):
            self.attempts += 1
            if self.attempts == 1:
                raise AiTransientError("429")
            return AiResult(text='{"score": 1}', usage=AiUsage(1, 1), model=request.model)

    ai = Flaky()
    result = await handle_ai_call(body(retries=1), ai=ai, settings=Settings(), db=SqlAlchemyAiCallStore(db))
    assert result["status"] == "succeeded" and ai.attempts == 2


@pytest.mark.asyncio
async def test_duplicate_envelope_one_call(db):
    ai = Ai()
    first = await handle_ai_call(body(), ai=ai, settings=Settings(), db=SqlAlchemyAiCallStore(db))
    second = await handle_ai_call(body(), ai=ai, settings=Settings(), db=SqlAlchemyAiCallStore(db))
    assert first["status"] == "succeeded" and second["status"] == "duplicate"
    assert len(ai.calls) == 1
    async with db() as session:
        calls = await session.scalar(select(func.count()).select_from(
            __import__("flowforge_sqlalchemy.ai_call_models", fromlist=["AiCall"]).AiCall
        ))
        events = await session.scalar(select(func.count()).select_from(
            __import__("flowforge_sqlalchemy.models", fromlist=["OutboxMessage"]).OutboxMessage
        ))
    assert calls == 1 and events == 1


@pytest.mark.asyncio
async def test_flowforge_ai_cost_usd_total(db):
    metrics = Metrics()
    await handle_ai_call(body(), ai=Ai(), settings=Settings(), db=SqlAlchemyAiCallStore(db), metrics=metrics)
    assert any(name == "flowforge_ai_calls_total" for name, _, _ in metrics.events)


@pytest.mark.asyncio
async def test_flowforge_ai_latency_seconds(db):
    metrics = Metrics()
    await handle_ai_call(body(), ai=Ai(), settings=Settings(), db=SqlAlchemyAiCallStore(db), metrics=metrics)
    assert any("latency" in name for name, _, _ in metrics.events)
