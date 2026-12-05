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
