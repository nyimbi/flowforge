"""Gate evaluation (P0-1 / P0-2).

Gates are evaluated in Phase 1 before a transition is selected. A gate
that does not pass blocks the transition (the engine tries the next
candidate). Any gate kind the engine cannot enforce fails closed.

This module is intentionally small and I/O-free except through injected
ports.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from flowforge.dsl.workflow_def import Gate, WorkflowDef
from flowforge.expr import evaluate
from flowforge.ports.types import Principal, Scope


class PermissionDeniedError(RuntimeError):
	"""A permission gate denied the transition."""


class GateNotSatisfiedError(RuntimeError):
	"""A gate blocked a transition candidate."""


class UnsupportedGateError(RuntimeError):
	"""Gate kind is not enforceable by this engine version."""


def _resolve_ref(value: str | None, eval_ctx: dict[str, Any]) -> str | None:
	if value is None:
		return None
	# Template refs are resolved by evaluating a plain string context lookup
	# only when explicitly shaped as {{context.x}}; otherwise literal.
	v = value.strip()
	if v.startswith("{{") and v.endswith("}}") :
		expr = v[2:-2].strip()
		# Minimal dotted lookup: context.foo.bar
		parts = expr.split(".")
		root = eval_ctx.get(parts[0])
		for part in parts[1:]:
			if isinstance(root, dict):
				root = root.get(part)
			else:
				return None
		return None if root is None else str(root)
	return value


async def evaluate_gate(
	gate: Gate,
	*,
	defn: WorkflowDef,
	eval_ctx: dict[str, Any],
	config: Any,
	principal: Principal | None,
	tenant_id: str | None,
	instance_id: str | None = None,
) -> None:
	"""Raise if *gate* does not pass.

	``PermissionDeniedError`` is raised for permission failures so callers
	can surface a stable error kind. Other failures raise
	``GateNotSatisfiedError``.
	"""
	kind = gate.kind

	if kind == "permission":
		perm = gate.permission
		if not perm:
			raise GateNotSatisfiedError("permission gate missing permission name")
		if principal is None:
			raise PermissionDeniedError(
				f"permission gate {perm!r} requires an authenticated principal"
			)
		# System principals are trusted internal actors (CLI/sim/migrations).
		if getattr(principal, "is_system", False):
			return
		if config.rbac is None:
			raise PermissionDeniedError(
				f"permission gate {perm!r} cannot be evaluated: no rbac port configured"
			)
		scope = Scope(tenant_id=tenant_id or "default")
		allowed = await config.rbac.has_permission(principal, perm, scope)
		if not allowed:
			raise PermissionDeniedError(
				f"principal {principal.user_id!r} lacks permission {perm!r} in tenant {scope.tenant_id!r}"
			)
		return

	if kind == "expr":
		if gate.expr is None:
			raise GateNotSatisfiedError("expr gate missing expr")
		ok = evaluate(gate.expr, eval_ctx)
		if not ok:
			raise GateNotSatisfiedError("expr gate evaluated to false")
		return

	if kind == "documents_complete":
		subject_id = _resolve_ref(gate.subject_id, eval_ctx)
		if not subject_id:
			# Fall back to the workflow instance id when no subject is declared.
			subject_id = instance_id
		docs_port = config.documents
		if docs_port is None:
			raise GateNotSatisfiedError(
				"documents_complete gate cannot be evaluated: no documents port configured"
			)
		kinds = [gate.subject_kind] if gate.subject_kind else None
		docs = await docs_port.list_for_subject(subject_id, kinds)
		if not docs:
			raise GateNotSatisfiedError(
				f"documents_complete gate: no documents for subject {subject_id!r}"
			)
		matching = [
			doc for doc in docs
			if not gate.task_kind or doc.get("task_kind") == gate.task_kind
		]
		if not matching:
			raise GateNotSatisfiedError(
				f"documents_complete gate: no documents of task_kind {gate.task_kind!r}"
			)
		for doc in matching:
			status = doc.get("status")
			complete = doc.get("complete")
			if complete is False:
				raise GateNotSatisfiedError(
					f"documents_complete gate: document {doc.get('id')!r} is incomplete"
				)
			if isinstance(status, str) and status.lower() not in {
				"complete",
				"completed",
				"approved",
				"signed",
				"valid",
			}:
				raise GateNotSatisfiedError(
					f"documents_complete gate: document {doc.get('id')!r} status={status!r}"
				)
		return

	if kind == "approval":
		# Fail closed: require explicit approval evidence in context.
		approvals = (eval_ctx.get("context") or {}).get("__approvals__", {})
		if not isinstance(approvals, dict):
			raise GateNotSatisfiedError("approval gate: __approvals__ must be an object")
		policy = gate.policy or "1_of_1"
		values = list(approvals.values())
		if policy == "1_of_1":
			key = str(gate.tier) if gate.tier is not None else (gate.ref or "default")
			if not approvals.get(key):
				raise GateNotSatisfiedError(
					f"approval gate (tier={gate.tier!r}, ref={gate.ref!r}) not satisfied"
				)
		elif policy == "2_of_2":
			actors = {
				str(v.get("actor")) if isinstance(v, dict) else str(v)
				for v in values
			}
			if len(actors) < 2:
				raise GateNotSatisfiedError("approval gate needs two distinct approvers")
		elif policy == "n_of_m":
			needed = gate.n or 1
			if len(values) < needed:
				raise GateNotSatisfiedError(
					f"approval gate needs {needed} approvals, found {len(values)}"
				)
		elif policy == "authority_tier":
			required = gate.tier or 1
			ok = any(
				(isinstance(v, dict) and int(v.get("tier", 0)) >= required)
				for v in values
			)
			if not ok:
				raise GateNotSatisfiedError(
					f"approval gate needs authority tier >= {required}"
				)
		else:
			raise GateNotSatisfiedError(f"unknown approval policy: {policy}")
		return

	if kind == "co_signature":
		if not gate.signers:
			raise GateNotSatisfiedError("co_signature gate: no signers declared")
		signatures = (eval_ctx.get("context") or {}).get("__signatures__", {})
		missing: list[str] = []
		for signer in gate.signers:
			item = signatures.get(signer) if isinstance(signatures, dict) else None
			if not isinstance(item, dict) or item.get("signed_by") != signer:
				missing.append(signer)
				continue
			if item.get("kind") != "co_signature":
				missing.append(signer)
				continue
			try:
				datetime.fromisoformat(str(item.get("at", "")))
			except ValueError:
				missing.append(signer)
		if missing:
			raise GateNotSatisfiedError("missing:" + ",".join(missing))
		return

	if kind == "compliance":
		regimes = {
			"GDPR", "SOX", "HIPAA", "PCI-DSS", "ISO27001", "SOC2",
			"NIST-800-53", "CCPA",
		}
		if gate.regime not in regimes:
			raise GateNotSatisfiedError(f"unknown compliance regime: {gate.regime}")
		key = gate.evidence_key or gate.regime
		records = (eval_ctx.get("context") or {}).get("__compliance__", {})
		item = records.get(key) if isinstance(records, dict) else None
		if not isinstance(item, dict):
			raise GateNotSatisfiedError(
				f"missing evidence for {gate.regime}:{key}"
			)
		if item.get("regime") != gate.regime or not item.get("verified_by"):
			raise GateNotSatisfiedError(
				f"missing evidence for {gate.regime}:{key}"
			)
		try:
			datetime.fromisoformat(str(item.get("verified_at", "")))
		except ValueError:
			raise GateNotSatisfiedError(
				f"missing evidence for {gate.regime}:{key}"
			)
		return

	if kind == "custom_webhook":
		url = gate.url or ""
		if not url.startswith("https://") and not url.startswith("webhook://"):
			raise GateNotSatisfiedError(
				"webhook url must be https or webhook://"
			)
		port = getattr(config, "webhook", None)
		if port is None:
			raise GateNotSatisfiedError("WebhookPort not configured")
		context = eval_ctx.get("context") or {}
		body: dict[str, Any] = {
			"instance_id": instance_id,
			"state": eval_ctx.get("state"),
			"event": eval_ctx.get("event"),
		}
		for path in gate.projection_paths:
			parts = path.split(".")
			value: Any = context
			for part in parts:
				value = value.get(part) if isinstance(value, dict) else None
			body[path] = value
		try:
			allowed = await asyncio.wait_for(
				port.check(
					url=url, method=gate.method, headers={},
					body=body, context=context,
				),
				timeout=gate.timeout_seconds,
			)
		except Exception:
			raise GateNotSatisfiedError("webhook check failed")
		if not allowed:
			raise GateNotSatisfiedError("webhook check denied")
		return

	if kind == "checklist_complete":
		checklists = (eval_ctx.get("context") or {}).get("__checklists__", {})
		ref = _resolve_ref(gate.ref, eval_ctx) or "default"
		if not isinstance(checklists, dict) or not checklists.get(ref):
			raise GateNotSatisfiedError(
				f"checklist_complete gate (ref={ref!r}) not satisfied"
			)
		return

	raise UnsupportedGateError(
		f"gate kind {kind!r} is not enforced by the engine; "
		"supported kinds: permission, expr, documents_complete, approval, "
		"checklist_complete, co_signature, compliance, custom_webhook"
	)


async def evaluate_transition_gates(
	gates: list[Gate],
	*,
	defn: WorkflowDef,
	eval_ctx: dict[str, Any],
	config: Any,
	principal: Principal | None,
	tenant_id: str | None,
	instance_id: str | None = None,
) -> None:
	for gate in gates:
		await evaluate_gate(
			gate,
			defn=defn,
			eval_ctx=eval_ctx,
			config=config,
			principal=principal,
			tenant_id=tenant_id,
			instance_id=instance_id,
		)
