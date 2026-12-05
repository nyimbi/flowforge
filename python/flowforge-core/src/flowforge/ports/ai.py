"""AiPort contract (M6 U6-1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AiRequest:
	model: str
	system: str
	prompt: str
	max_tokens: int
	timeout_seconds: int


@dataclass(frozen=True)
class AiUsage:
	input_tokens: int
	output_tokens: int


@dataclass(frozen=True)
class AiResult:
	text: str
	usage: AiUsage
	model: str


class AiTransientError(RuntimeError):
	"""Timeout, HTTP 429, HTTP 5xx. The caller may retry."""


class AiPermanentError(RuntimeError):
	"""Any other provider error. Not retried."""


class AiPort(Protocol):
	async def complete(self, request: AiRequest) -> AiResult: ...
