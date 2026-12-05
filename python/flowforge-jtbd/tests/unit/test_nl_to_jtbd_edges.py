"""NlToJtbdGenerator: best-candidate fallback, generate_many aggregation, and exhaustion.

The LLM is the only double (the scripted provider from test_ai_nl_to_jtbd).
"""

from __future__ import annotations

import pytest

from flowforge_jtbd.ai.nl_to_jtbd import NlToJtbdError, NlToJtbdGenerator
from tests.unit.test_ai_nl_to_jtbd import _low_quality_spec_json, _ScriptedLlm, _valid_spec_json


async def test_best_candidate_is_returned_when_the_last_attempt_is_unparseable() -> None:
	llm = _ScriptedLlm([_low_quality_spec_json(), "not json at all"])
	generator = NlToJtbdGenerator(llm=llm, max_retries=1, quality_threshold=101)

	result = await generator.generate("A claimant submits a new claim through the portal.")

	assert result.raw_output == _low_quality_spec_json()
	assert result.retried is False
	assert len(llm.calls) == 2


async def test_lower_quality_retry_does_not_replace_the_best_candidate() -> None:
	llm = _ScriptedLlm([_valid_spec_json(), _low_quality_spec_json()])
	generator = NlToJtbdGenerator(llm=llm, max_retries=1, quality_threshold=101)

	result = await generator.generate("A claimant submits a new claim through the portal.")

	assert result.raw_output == _valid_spec_json()
	assert result.retried is False
	assert len(llm.calls) == 2


async def test_generate_many_reports_every_failed_description() -> None:
	llm = _ScriptedLlm(["not json", "still not json"])
	generator = NlToJtbdGenerator(llm=llm, max_retries=1)

	with pytest.raises(NlToJtbdError, match="generate_many: 1 description\\(s\\) failed"):
		await generator.generate_many(["A claimant submits a new claim through the portal."])


async def test_zero_attempt_budget_reports_pipeline_exhaustion() -> None:
	generator = NlToJtbdGenerator(llm=_ScriptedLlm([]), max_retries=-1)

	with pytest.raises(NlToJtbdError, match="pipeline exhausted"):
		await generator.generate("A claimant submits a new claim through the portal.")
