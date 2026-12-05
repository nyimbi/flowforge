from __future__ import annotations

from dataclasses import dataclass

from flowforge.ports.ai import AiResult, AiUsage
from flowforge_ai.draft import draft_workflow


@dataclass
class FakeAi:
    text: str

    async def complete(self, request):
        return AiResult(text=self.text, usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)


async def test_draft_ok():
    ai = FakeAi(text='{"key":"k","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"}]}')
    out = await draft_workflow("make a workflow", ai=ai, model="m")
    assert out.proposal is not None
    assert out.errors == []


class FailingAi:
    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    async def complete(self, request):
        self.calls += 1
        raise self.exc


class BadJsonAi:
    async def complete(self, request):
        return AiResult(text="not json", usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)


class FencedAi:
    async def complete(self, request):
        return AiResult(text='```json\n{"key":"x"}\n```', usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)


async def test_draft_permanent_error():
    from flowforge.ports.ai import AiPermanentError
    out = await draft_workflow("desc", ai=FailingAi(AiPermanentError("bad")), model="m")
    assert out.proposal is None and out.errors


async def test_draft_transient_retries():
    import asyncio
    from flowforge.ports.ai import AiTransientError

    class FlakyAi:
        def __init__(self):
            self.calls = 0

        async def complete(self, request):
            self.calls += 1
            if self.calls == 1:
                raise AiTransientError("429")
            return AiResult(text='{"key":"x"}', usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)

    orig = asyncio.sleep
    asyncio.sleep = lambda _: orig(0)
    try:
        ai = FlakyAi()
        out = await draft_workflow("desc", ai=ai, model="m")
        assert out.proposal is not None and ai.calls == 2
    finally:
        asyncio.sleep = orig


async def test_draft_transient_twice():
    from flowforge.ports.ai import AiTransientError
    import asyncio
    orig = asyncio.sleep
    asyncio.sleep = lambda _: orig(0)
    try:
        out = await draft_workflow("desc", ai=FailingAi(AiTransientError("x")), model="m")
        assert out.proposal is None and out.errors
    finally:
        asyncio.sleep = orig


async def test_draft_invalid_and_fenced_json():
    out = await draft_workflow("desc", ai=BadJsonAi(), model="m")
    assert out.proposal is None and out.errors
    out = await draft_workflow("desc", ai=FencedAi(), model="m")
    assert out.proposal == {"key": "x"}


async def test_draft_transient_then_permanent():
    from flowforge.ports.ai import AiTransientError, AiPermanentError
    import asyncio

    class FlakyPermanent:
        def __init__(self):
            self.calls = 0

        async def complete(self, request):
            self.calls += 1
            if self.calls == 1:
                raise AiTransientError("429")
            raise AiPermanentError("bad")

    orig = asyncio.sleep
    asyncio.sleep = lambda _: orig(0)
    try:
        out = await draft_workflow("desc", ai=FlakyPermanent(), model="m")
        assert out.proposal is None and out.errors == ["bad"]
    finally:
        asyncio.sleep = orig


async def test_draft_fenced_invalid_json():
    class BadFenceAi:
        async def complete(self, request):
            return AiResult(text="```json\nnot json\n```", usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)

    out = await draft_workflow("desc", ai=BadFenceAi(), model="m")
    assert out.proposal is None and out.errors
