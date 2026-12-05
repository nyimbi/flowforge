"""Audit metric emission is fire-and-forget: a failing metrics backend never breaks audit writes."""

from __future__ import annotations

import dataclasses

from flowforge import config as ff
from flowforge.testing.port_fakes import InMemoryMetrics
from flowforge_audit_pg.sink import _emit_metric


class _BrokenMetrics:
	def emit(self, name: str, value: float, labels: dict) -> None:
		raise RuntimeError("metrics backend unavailable")


def test_emit_records_point_when_metrics_configured():
	metrics = InMemoryMetrics()
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics)):
		_emit_metric("flowforge_audit_test_total", 2.0, {"tenant": "t1"})
	assert metrics.points == [("flowforge_audit_test_total", 2.0, {"tenant": "t1"})]


def test_emit_is_a_no_op_without_metrics():
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=None)):
		_emit_metric("flowforge_audit_test_total")


def test_emit_swallows_backend_failure():
	with ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=_BrokenMetrics())):
		_emit_metric("flowforge_audit_test_total")
