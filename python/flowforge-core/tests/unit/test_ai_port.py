from __future__ import annotations

import dataclasses

import pytest

from flowforge.ports.ai import AiPort, AiRequest, AiPermanentError, AiResult, AiTransientError, AiUsage


def test_dataclasses_frozen():
    r = AiRequest(model="m", system="s", prompt="p", max_tokens=1, timeout_seconds=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.model = "x"  # type: ignore[misc]


def test_errors_are_runtimeerror():
    assert issubclass(AiTransientError, RuntimeError)
    assert issubclass(AiPermanentError, RuntimeError)


def test_ai_result_frozen():
    u = AiUsage(input_tokens=1, output_tokens=2)
    r = AiResult(text="t", usage=u, model="m")
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.text = "x"  # type: ignore[misc]
