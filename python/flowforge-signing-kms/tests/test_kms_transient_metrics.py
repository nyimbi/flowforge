"""Transient KMS failures are counted, and a broken metrics sink never hides them."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from flowforge import config as ff
from flowforge.testing.port_fakes import InMemoryMetrics
from flowforge_signing_kms.errors import KmsTransientError
from flowforge_signing_kms.kms import GcpKmsSigning

from .test_kms import DeadlineExceeded, _AwsClientError, _AwsStubClient, _GcpStubClient, _aws_signer


class _BrokenMetrics:
	def emit(self, name: str, value: float, labels: dict) -> None:
		raise RuntimeError("metrics backend unavailable")


class _ThrottledGcp(_GcpStubClient):
	def mac_sign(self, request: dict):
		raise DeadlineExceeded("kms deadline exceeded")


def _gcp_signer(client: _GcpStubClient) -> GcpKmsSigning:
	return GcpKmsSigning(key_version_name="projects/p/keyRings/r/cryptoKeys/k/cryptoKeyVersions/1", client=client, use_mac=True)


def _with_metrics(metrics):
	return ff.use_runtime_config(dataclasses.replace(ff.snapshot_runtime_config(), metrics=metrics))


def test_aws_throttling_is_counted_as_transient():
	metrics = InMemoryMetrics()
	client = _AwsStubClient(fail=_AwsClientError("ThrottlingException"))
	with _with_metrics(metrics):
		with pytest.raises(KmsTransientError):
			asyncio.run(_aws_signer(client).sign_payload(b"payload"))
	assert [name for name, _, _ in metrics.points] == ["flowforge_kms_transient_errors_total"]


def test_aws_transient_error_survives_a_broken_metrics_sink():
	with _with_metrics(_BrokenMetrics()):
		with pytest.raises(KmsTransientError):
			asyncio.run(_aws_signer(_AwsStubClient(fail=_AwsClientError("ThrottlingException"))).sign_payload(b"p"))


def test_gcp_deadline_is_counted_as_transient():
	metrics = InMemoryMetrics()
	with _with_metrics(metrics):
		with pytest.raises(KmsTransientError):
			asyncio.run(_gcp_signer(_ThrottledGcp()).sign_payload(b"payload"))
	assert [name for name, _, _ in metrics.points] == ["flowforge_kms_transient_errors_total"]


def test_gcp_transient_error_survives_a_broken_metrics_sink():
	with _with_metrics(_BrokenMetrics()):
		with pytest.raises(KmsTransientError):
			asyncio.run(_gcp_signer(_ThrottledGcp()).sign_payload(b"payload"))

