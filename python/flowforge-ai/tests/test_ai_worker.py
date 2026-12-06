from __future__ import annotations

import pytest
from types import SimpleNamespace

from flowforge.ports.ai import AiPermanentError, AiResult, AiRequest, AiTransientError, AiUsage
from flowforge_ai.worker import handle_ai_call, tenant_key, render_prompt


class Settings:
    def __init__(self, **values):
        self.values = values

    async def get(self, key):
        return self.values.get(key)


class Db:
    def __init__(self, spent=0.0):
        self.refusals = []
        self.successes = []
        self.spent_value = spent

    async def record_refusal(self, body, reason):
        self.refusals.append(reason)

    async def record_success(self, body, output, sha, result, attempts):
        self.successes.append((output, sha, attempts))

    async def finish_call(self, body, output, sha, result, attempts, event_kind):
        self.successes.append((output, sha, attempts, event_kind))

    async def spent_this_month(self, tenant_id):
        return self.spent_value


class Ai:
    def __init__(self, result=None, exc=None):
        self.result = result or AiResult(text='{"score":1}', usage=AiUsage(input_tokens=1, output_tokens=1), model="m")
        self.exc = exc
        self.calls = 0

    async def complete(self, request: AiRequest):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.result


BASE = {
    "tenant_id": "t1", "model": "claude-sonnet-5-5", "prompt_template": "hi {{x}}",
    "values": {"x": 1}, "max_tokens": 10, "max_cost_usd": 100, "retries": 0,
}


def _settings(**overrides):
    values = {
        tenant_key("t1", "enabled"): True,
        tenant_key("t1", "model_allow_list"): ["claude-sonnet-5-5"],
        tenant_key("t1", "pricing"): {"claude-sonnet-5-5": {"input_per_mtok": 1, "output_per_mtok": 1}},
        tenant_key("t1", "budget_usd_month"): 100,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_disabled_refuses():
    db = Db()
    ai = Ai()
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=ai, settings=_settings(**{tenant_key("t1", "enabled"): False}), db=db)
    assert r["reason"] == "disabled" and ai.calls == 0 and db.refusals == ["disabled"]


@pytest.mark.asyncio
async def test_allow_list_refuses():
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "model": "other"}), ai=Ai(), settings=_settings(), db=Db())
    assert r["reason"] == "model_not_allowed"


@pytest.mark.asyncio
async def test_cost_cap_refuses():
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "max_cost_usd": 0.0000001}), ai=Ai(), settings=_settings(), db=Db())
    assert r["reason"] == "cost_cap"


@pytest.mark.asyncio
async def test_budget_refuses():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(**{tenant_key("t1", "budget_usd_month"): 0}), db=Db(spent=1))
    assert r["reason"] == "budget"


@pytest.mark.asyncio
async def test_success_fires_result():
    ai = Ai()
    db = Db()
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=ai, settings=_settings(), db=db)
    assert r["status"] == "succeeded" and r["output"] == {"score": 1}
    assert r["event"] == "wf.ai.result"


@pytest.mark.asyncio
async def test_unpriced_model_refuses():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(**{tenant_key("t1", "pricing"): {}}), db=Db())
    assert r["reason"] == "unpriced_model"


@pytest.mark.asyncio
async def test_schema_mismatch_no_retry():
    ai = Ai(result=AiResult(text="not json", usage=AiUsage(input_tokens=1, output_tokens=1), model="m"))
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=ai, settings=_settings(), db=Db())
    assert r["reason"] == "schema_mismatch" and ai.calls == 1


@pytest.mark.asyncio
async def test_transient_retry():
    ai = Ai()
    attempts = []

    class FlakyAi:
        async def complete(self, request):
            attempts.append(1)
            if len(attempts) == 1:
                raise AiTransientError("429")
            return ai.result

    r = await handle_ai_call(SimpleNamespace(body={**BASE, "retries": 1}), ai=FlakyAi(), settings=_settings(), db=Db())
    assert r["status"] == "succeeded" and r["attempts"] == 2


@pytest.mark.asyncio
async def test_permanent_error():
    class PermAi:
        async def complete(self, request):
            raise AiPermanentError("400")

    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=PermAi(), settings=_settings(), db=Db())
    assert r["reason"] == "provider_error"


def test_render_prompt():
    assert render_prompt("hello {{x}}", {"x": "world"}) == "hello world"


class BadMetrics:
    def emit(self, *a, **k):
        raise RuntimeError("metric down")


class BadSettings(Settings):
    async def get(self, key):
        raise RuntimeError("settings down")


@pytest.mark.asyncio
async def test_metrics_failure_does_not_break():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(), metrics=BadMetrics(), db=Db())
    assert r["status"] == "succeeded"


@pytest.mark.asyncio
async def test_settings_failure_defaults_to_disabled():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=BadSettings(), db=Db())
    assert r["reason"] == "disabled"


@pytest.mark.asyncio
async def test_db_failure_does_not_break():
    class BadDb(Db):
        async def spent_this_month(self, tenant_id):
            raise RuntimeError("db down")

        async def record_success(self, *a):
            raise RuntimeError("db down")

    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(), db=BadDb())
    assert r["status"] == "succeeded"


@pytest.mark.asyncio
async def test_refusal_metrics_failure():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(**{tenant_key("t1", "enabled"): False}), metrics=BadMetrics(), db=Db())
    assert r["reason"] == "disabled"


@pytest.mark.asyncio
async def test_retry_exhausted():
    class AlwaysTransient:
        async def complete(self, request):
            raise AiTransientError("429")

    r = await handle_ai_call(SimpleNamespace(body={**BASE, "retries": 1}), ai=AlwaysTransient(), settings=_settings(), db=Db())
    assert r["reason"].startswith("provider_error")


@pytest.mark.asyncio
async def test_no_db():
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(), db=None)
    assert r["status"] == "succeeded"
    r2 = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(**{tenant_key("t1", "enabled"): False}), db=None)
    assert r2["reason"] == "disabled"


@pytest.mark.asyncio
async def test_review_creates_task_no_result():
    class ReviewDb(Db):
        def __init__(self):
            super().__init__()
            self.tasks = []

        async def emit_human_task(self, body, output):
            self.tasks.append(output)

    db = ReviewDb()
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "review": True}), ai=Ai(), settings=_settings(), db=db)
    assert r["status"] == "awaiting_review"
    assert r["event"] == "wf.human_task.create"
    assert db.successes[-1][3] == "wf.human_task.create"


@pytest.mark.asyncio
async def test_review_task_emit_failure_still_returns():
    class BrokenReviewDb(Db):
        async def emit_human_task(self, body, output):
            raise RuntimeError("emit failed")

    r = await handle_ai_call(SimpleNamespace(body={**BASE, "review": True}), ai=Ai(), settings=_settings(), db=BrokenReviewDb())
    assert r["status"] == "awaiting_review"


@pytest.mark.asyncio
async def test_review_without_db():
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "review": True}), ai=Ai(), settings=_settings(), db=None)
    assert r["status"] == "awaiting_review"


@pytest.mark.asyncio
async def test_transactional_finish_call_emits_review_task():
    class TxDb(Db):
        def __init__(self):
            super().__init__()
            self.events = []

        async def finish_call(self, body, output, sha, result, attempts, event_kind):
            self.events.append((event_kind, output))

    db = TxDb()
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "review": True}), ai=Ai(), settings=_settings(), db=db)
    assert r["event"] == "wf.human_task.create"
    assert db.events == [("wf.human_task.create", {"score": 1})]


@pytest.mark.asyncio
async def test_transactional_finish_call_emits_result():
    class TxDb(Db):
        def __init__(self):
            super().__init__()
            self.events = []

        async def finish_call(self, body, output, sha, result, attempts, event_kind):
            self.events.append((event_kind, output))

    db = TxDb()
    r = await handle_ai_call(SimpleNamespace(body=BASE), ai=Ai(), settings=_settings(), db=db)
    assert r["event"] == "wf.ai.result"
    assert db.events[0][0] == "wf.ai.result"


@pytest.mark.asyncio
async def test_review_fallback_without_finish_call():
    class LegacyDb(Db):
        def __init__(self):
            super().__init__()
            self.tasks = []

        def __getattribute__(self, name):
            if name == "finish_call":
                raise AttributeError(name)
            return super().__getattribute__(name)

        async def emit_human_task(self, body, output):
            self.tasks.append(output)

    db = LegacyDb()
    r = await handle_ai_call(SimpleNamespace(body={**BASE, "review": True}), ai=Ai(), settings=_settings(), db=db)
    assert r["status"] == "awaiting_review" and db.tasks == [{"score": 1}]
