"""Pydantic models for workflow definitions.

Mirrors ``docs/workflow-framework-portability.md`` §6.2.d. Lives in pure
data — no behaviour. The compiler validates instances; the engine reads
them.
"""

from __future__ import annotations
from datetime import datetime

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field as PField, model_validator


# audit-2026 C-11: shape-validate Guard.expr at parse time. The expression
# evaluator already rejects malformed shapes at runtime (E-35 ArityMismatch)
# but a dict with two keys is structurally meaningless — caught here it
# fails fast with a useful error rather than surviving until guard
# evaluation.
def _validate_expr_shape(value: Any) -> Any:
	"""Validate the AST shape of a Guard.expr.

	Allowed shapes:
	* literals (str, int, float, bool, None)
	* arrays (recursively validated)
	* single-key dicts (the op-call form ``{"<op>": <args>}``); the args
	  payload is recursively validated
	* the special path-ref string form is permitted as-is

	Multi-key dicts are rejected — they're never valid op calls and
	never literal expressions in the JTBD/workflow DSL.
	"""

	if value is None or isinstance(value, (bool, int, float, str)):
		return value
	if isinstance(value, list):
		for child in value:
			_validate_expr_shape(child)
		return value
	if isinstance(value, dict):
		if len(value) != 1:
			raise ValueError(
				f"Guard.expr dict must have exactly one key (op-call form), "
				f"got {len(value)} keys: {sorted(value)!r}"
			)
		(_, raw), = value.items()
		_validate_expr_shape(raw)
		return value
	raise ValueError(f"Guard.expr value of unsupported type {type(value).__name__}")

StateKind = Literal[
	"manual_review",
	"automatic",
	"parallel_fork",
	"parallel_join",
	"parallel_map",
	"timer",
	"signal_wait",
	"subworkflow",
	"ai_call",
	"hibernate",
	"terminal_success",
	"terminal_fail",
]

GateKind = Literal[
	"permission",
	"documents_complete",
	"checklist_complete",
	"approval",
	"co_signature",
	"compliance",
	"custom_webhook",
	"expr",
]

EffectKind = Literal[
	"create_entity",
	"update_entity",
	"set",
	"notify",
	"audit",
	"emit_signal",
	"start_subworkflow",
	"compensate",
	"http_call",
	"fork_items",
	"hibernate",
	"ai_call",
]

TriggerKind = Literal["cron", "interval", "once"]
MisfirePolicy = Literal["fire_once", "skip"]
SlaClock = Literal["calendar", "business"]


class Guard(BaseModel):
	model_config = ConfigDict(extra="forbid")

	kind: Literal["expr"] = "expr"
	# audit-2026 C-11: shape-validate at parse time so multi-key dict
	# expressions fail with a useful error before the engine touches them.
	expr: Annotated[Any, AfterValidator(_validate_expr_shape)] = True


class Gate(BaseModel):
	model_config = ConfigDict(extra="forbid")

	kind: GateKind
	permission: str | None = None
	policy: str | None = None
	tier: int | None = None
	# P0-1: expr gates need an expression; documents_complete needs a subject.
	expr: Annotated[Any, AfterValidator(_validate_expr_shape)] | None = None
	subject_kind: str | None = None
	subject_id: str | None = None
	task_kind: str | None = None
	ref: str | None = None
	signers: list[str] = PField(default_factory=list)
	regime: str | None = None
	evidence_key: str | None = None
	url: str | None = None
	method: Literal["GET", "POST"] = "POST"
	timeout_seconds: int = 5
	projection_paths: list[str] = PField(default_factory=list)
	n: int | None = None
	m: int | None = None


class RetryPolicy(BaseModel):
	model_config = ConfigDict(extra="forbid")

	max_attempts: int = PField(default=3, ge=1, le=100)
	backoff_seconds: int = PField(default=60, ge=0, le=86400)
	backoff_multiplier: float = PField(default=2.0, ge=1.0, le=10.0)
	max_backoff_seconds: int = PField(default=3600, ge=0, le=86400)


class AiCallSpec(BaseModel):
	"""Configuration of an ``ai_call`` effect (M7 U7-1, AX-01)."""

	model_config = ConfigDict(extra="forbid")

	model: str | None = None
	prompt_template: str
	inputs: dict[str, str] = PField(default_factory=dict)
	output_schema: dict[str, Any] = PField(default_factory=dict)
	max_tokens: int = PField(default=1024, ge=1, le=8192)
	max_cost_usd: float = PField(default=0.50, gt=0, le=50)
	timeout_seconds: int = PField(default=60, ge=1, le=300)
	retries: int = PField(default=2, ge=0, le=3)
	review: bool = False

	@model_validator(mode="after")
	def _check(self) -> "AiCallSpec":
		import re

		from jsonschema import Draft202012Validator

		for name in re.findall(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}", self.prompt_template):
			if name not in self.inputs:
				raise ValueError(f"placeholder {{{{{name}}}}} has no input")
		path = re.compile(r"^context(\.[A-Za-z_][A-Za-z0-9_]*)+$")
		for value in self.inputs.values():
			if not path.match(value or ""):
				raise ValueError(f"invalid input path: {value}")
		try:
			Draft202012Validator.check_schema(self.output_schema)
		except Exception as exc:  # jsonschema.SchemaError and friends
			raise ValueError("output_schema is not valid JSON Schema") from exc
		if self.review:
			msg = "review requires string, number, boolean, enum, or date fields"
			for prop in (self.output_schema.get("properties") or {}).values():
				if not isinstance(prop, dict) or prop.get("type") not in (
					"string", "number", "boolean",
				):
					raise ValueError(msg)
		return self


class Effect(BaseModel):
	model_config = ConfigDict(extra="forbid")

	kind: EffectKind
	entity: str | None = None
	target: str | None = None
	expr: Any = None
	values: dict[str, Any] | None = None
	template: str | None = None
	signal: str | None = None
	subworkflow_key: str | None = None
	compensation_kind: str | None = None
	url: str | None = None
	retry: RetryPolicy | None = None
	ai: Any = None
	hibernate_seconds: int | None = None

	@model_validator(mode="after")
	def _ai_call_spec_valid(self) -> "Effect":
		# A bare ``ai_call`` effect stays valid; when a host supplies config it
		# is validated so the TS editor can mirror these exact messages.
		if self.ai is not None and self.kind != "ai_call":
			raise ValueError("ai config only allowed on ai_call effects")
		if self.kind == "ai_call" and self.ai is not None and not isinstance(self.ai, AiCallSpec):
			self.ai = AiCallSpec.model_validate(self.ai)
		return self


class Sla(BaseModel):
	model_config = ConfigDict(extra="forbid")

	warn_pct: int | None = None
	breach_seconds: int | None = None
	pause_aware: bool = True
	clock: Literal["calendar", "business"] = "calendar"
	calendar_key: str | None = None

	@model_validator(mode="after")
	def _business_needs_calendar(self) -> "Sla":
		if self.clock == "business" and not self.calendar_key:
			raise ValueError("business clock needs calendar_key")
		return self


class State(BaseModel):
	model_config = ConfigDict(extra="forbid")

	name: str
	kind: StateKind
	swimlane: str | None = None
	form_spec_id: str | None = None
	documents: list[dict[str, Any]] = PField(default_factory=list)
	sla: Sla | None = None
	subworkflow_key: str | None = None
	# parallel_map: dot-path into context whose value is the list to iterate
	fork_items_expr: str | None = None
	# hibernate: seconds to sleep before auto-waking (0 = manual wake only)
	hibernate_seconds: int | None = None
	# timer: seconds the instance waits before ``timer_elapsed`` may fire
	timer_seconds: int | None = PField(default=None, ge=1)
	# signal_wait: event name the instance waits for; outgoing transitions use it
	signal_name: str | None = None
	subworkflow_input: dict[str, str] = PField(default_factory=dict)
	subworkflow_output: dict[str, str] = PField(default_factory=dict)
	subworkflow_close: Literal["terminate", "abandon", "request_cancel"] = "request_cancel"
	subworkflow_timeout_seconds: int | None = PField(default=None, ge=1)
	ai: Any = None

	@model_validator(mode="after")
	def _ai_call_spec_valid(self) -> "State":
		if self.ai is not None:
			if self.kind != "ai_call":
				raise ValueError("ai config only allowed on ai_call states")
			if not isinstance(self.ai, AiCallSpec):
				self.ai = AiCallSpec.model_validate(self.ai)
		return self

	@model_validator(mode="after")
	def _subworkflow_mapping_valid(self) -> "State":
		import re
		in_re = re.compile(r"^context(\.[A-Za-z_][A-Za-z0-9_]*)+$")
		out_key_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
		for k, v in (self.subworkflow_input or {}).items():
			if not in_re.match(v or ""):
				raise ValueError(f"invalid mapping path: {v}")
		for k, v in (self.subworkflow_output or {}).items():
			if not out_key_re.match(k or ""):
				raise ValueError(f"invalid mapping path: {k}")
			if not in_re.match(v or ""):
				raise ValueError(f"invalid mapping path: {v}")
		has_mapping = bool(self.subworkflow_input) or bool(self.subworkflow_output)
		if has_mapping and self.kind != "subworkflow":
			raise ValueError(f"subworkflow mapping on non-subworkflow state: {self.name}")
		if self.kind == "subworkflow" and not self.subworkflow_key:
			raise ValueError(f"subworkflow_key required for state {self.name}")
		return self


class Transition(BaseModel):
	model_config = ConfigDict(extra="forbid")

	id: str
	event: str
	from_state: str
	to_state: str
	priority: int = 0
	guards: list[Guard] = PField(default_factory=list)
	gates: list[Gate] = PField(default_factory=list)
	effects: list[Effect] = PField(default_factory=list)


class EscalationTrigger(BaseModel):
	model_config = ConfigDict(extra="forbid")

	kind: Literal["sla_warn", "sla_breach", "manual"]
	state: str | None = None


class EscalationAction(BaseModel):
	model_config = ConfigDict(extra="forbid")

	kind: Literal["notify", "reassign", "fire_event", "create_ops_task"]
	role: str | None = None
	template: str | None = None
	level: int = PField(default=1, ge=1)
	after_seconds: int = PField(default=0, ge=0)
	repeat: bool = False


class Escalation(BaseModel):
	model_config = ConfigDict(extra="forbid")

	trigger: EscalationTrigger
	actions: list[EscalationAction] = PField(default_factory=list)
	cooldown_seconds: int = 600
	level: int = PField(default=1, ge=1)
	after_seconds: int = PField(default=0, ge=0)
	repeat: bool = False


class ExecutionPolicy(BaseModel):
	"""Declarative execution policy for retries/delays/timeouts (pgflow-inspired)."""

	model_config = ConfigDict(extra="forbid")

	max_attempts: int = PField(default=3, ge=1, le=100)
	backoff_seconds: int = PField(default=5, ge=0, le=86400)
	timeout_seconds: int | None = PField(default=None, ge=1, le=86400)
	delay_seconds: int = PField(default=0, ge=0, le=86400)
	# None keeps the linear schedule (base * attempt); a value makes it exponential.
	backoff_multiplier: float | None = PField(default=None, ge=1.0, le=10.0)
	max_backoff_seconds: int = PField(default=3600, ge=0, le=86400)
	jitter: float = PField(default=0.0, ge=0.0, le=1.0)


class Trigger(BaseModel):
	model_config = ConfigDict(extra="forbid")

	id: str = PField(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
	kind: TriggerKind
	expr: str | None = None
	every_seconds: int | None = PField(default=None, ge=60, le=31536000)
	at: datetime | None = None
	timezone: str = "UTC"
	misfire: MisfirePolicy = "fire_once"
	misfire_grace_seconds: int = PField(default=300, ge=0, le=86400)
	enabled: bool = True
	event: str = "scheduled"
	payload: dict[str, Any] = PField(default_factory=dict)

	@model_validator(mode="after")
	def _check_kind(self) -> "Trigger":
		if self.kind == "cron":
			if self.expr is None or self.every_seconds is not None or self.at is not None:
				raise ValueError("cron trigger needs expr only")
			if self.expr is not None:  # pragma: no branch
				fields = self.expr.split()
				if len(fields) != 5:
					raise ValueError("cron trigger needs expr only")
		elif self.kind == "interval":
			if self.every_seconds is None or self.expr is not None or self.at is not None:
				raise ValueError("interval trigger needs every_seconds only")
		elif self.kind == "once":
			if self.at is None or self.expr is not None or self.every_seconds is not None:
				raise ValueError("once trigger needs at only")
			if getattr(self.at, "tzinfo", None) is None:
				raise ValueError("once trigger needs tz-aware at")
		try:
			from zoneinfo import ZoneInfo
			ZoneInfo(self.timezone)
		except Exception:
			raise ValueError(f"unknown timezone: {self.timezone}")
		return self

class WorkflowDef(BaseModel):
	model_config = ConfigDict(extra="forbid")

	key: str
	version: str
	subject_kind: str
	initial_state: str
	metadata: dict[str, Any] = PField(default_factory=dict)
	execution: ExecutionPolicy | None = None
	states: list[State]
	transitions: list[Transition] = PField(default_factory=list)
	escalations: list[Escalation] = PField(default_factory=list)
	triggers: list[Trigger] = PField(default_factory=list)

	@model_validator(mode="after")
	def _unique_trigger_ids(self) -> "WorkflowDef":
		ids = [t.id for t in self.triggers]
		seen = set()
		for tid in ids:
			if tid in seen:
				raise ValueError(f"duplicate trigger id: {tid}")
			seen.add(tid)
		# escalation uniqueness per state
		by_state: dict[str, set[int]] = {}
		for esc in self.escalations:
			st = esc.trigger.state
			if st is None:
				continue
			by_state.setdefault(st, set())
			if esc.level in by_state[st]:
				raise ValueError(f"duplicate escalation level {esc.level} on state {st}")
			by_state[st].add(esc.level)
		return self
