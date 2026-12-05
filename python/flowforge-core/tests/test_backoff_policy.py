"""Backoff schedule and the execution policy fields that drive it.

``compute_backoff_seconds`` is pure: the jitter source is injected, so every
schedule here is exact.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl.workflow_def import ExecutionPolicy
from flowforge.engine.backoff import compute_backoff_seconds


def test_linear_schedule_is_kept_when_no_multiplier_is_given() -> None:
	assert [compute_backoff_seconds(base=10, attempt=a) for a in (1, 2, 3)] == [10, 20, 30]


def test_exponential_schedule_doubles_with_a_multiplier() -> None:
	delays = [compute_backoff_seconds(base=10, attempt=a, multiplier=2.0) for a in (1, 2, 3, 4)]
	assert delays == [10, 20, 40, 80]


def test_the_cap_bounds_every_delay() -> None:
	delays = [compute_backoff_seconds(base=10, attempt=a, multiplier=2.0, cap=50) for a in (1, 2, 3, 4)]
	assert delays == [10, 20, 40, 50]


def test_zero_base_means_no_delay() -> None:
	assert compute_backoff_seconds(base=0, attempt=3, multiplier=2.0) == 0


def test_full_jitter_uses_the_injected_source_within_the_band() -> None:
	low = compute_backoff_seconds(base=100, attempt=1, jitter=0.5, rng=lambda: 0.0)
	high = compute_backoff_seconds(base=100, attempt=1, jitter=0.5, rng=lambda: 0.999)
	assert low == 50
	assert 99 <= high <= 100


def test_zero_jitter_ignores_the_source() -> None:
	assert compute_backoff_seconds(base=40, attempt=1, jitter=0.0, rng=lambda: 0.0) == 40


def test_execution_policy_accepts_the_pgflow_style_fields() -> None:
	policy = ExecutionPolicy(backoff_multiplier=2.0, max_backoff_seconds=600, jitter=0.25)
	assert policy.backoff_multiplier == 2.0
	assert policy.max_backoff_seconds == 600
	assert policy.jitter == 0.25


@pytest.mark.parametrize("jitter", [-0.1, 1.5])
def test_execution_policy_rejects_jitter_outside_zero_to_one(jitter: float) -> None:
	with pytest.raises(ValidationError):
		ExecutionPolicy(jitter=jitter)


def test_execution_policy_defaults_keep_the_linear_legacy_behaviour() -> None:
	policy = ExecutionPolicy()
	assert policy.backoff_multiplier is None
	assert policy.jitter == 0.0
	assert policy.max_backoff_seconds == 3600
