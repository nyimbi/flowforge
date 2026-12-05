"""Retry delay schedule shared by the engine and the outbox worker.

Linear when no multiplier is given (the historical worker schedule),
exponential otherwise. Jitter scales the delay into ``[d * (1 - jitter), d]``
so retries from many instances do not land on the same tick. The jitter
source is injected so schedules are reproducible in tests.
"""

from __future__ import annotations

import random
from collections.abc import Callable


def compute_backoff_seconds(
	*,
	base: int,
	attempt: int,
	multiplier: float | None = None,
	cap: int = 3600,
	jitter: float = 0.0,
	rng: Callable[[], float] = random.random,
) -> int:
	"""Delay before retry number *attempt* (1-based: the attempt that just failed)."""
	if base <= 0:
		return 0
	if multiplier is None:
		delay = float(base * attempt)
	else:
		delay = base * multiplier ** (attempt - 1)
	delay = min(delay, float(cap))
	if jitter > 0:
		delay = delay * (1.0 - jitter + jitter * rng())
	return int(delay)


__all__ = ["compute_backoff_seconds"]
