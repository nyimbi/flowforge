"""U11: OTel telemetry sink and separate installer."""

from __future__ import annotations

import pytest

from flowforge import config as ff
from flowforge_otel import OtelTelemetrySink, install_telemetry
from flowforge_otel.telemetry import TelemetryEvent


class _Instrument:
    def __init__(self):
        self.calls = []

    def add(self, value, attributes):
        self.calls.append((value, dict(attributes)))

    def record(self, value, attributes):
        self.calls.append((value, dict(attributes)))


class _Meter:
    def __init__(self):
        self.counters = {}
        self.histograms = {}

    def create_counter(self, name):
        self.counters.setdefault(name, _Instrument())
        return self.counters[name]

    def create_histogram(self, name):
        self.histograms.setdefault(name, _Instrument())
        return self.histograms[name]


async def test_otel_sink_emits_metrics():
    meter = _Meter()
    sink = OtelTelemetrySink(meter=meter)
    await sink([
        TelemetryEvent("view", {"surface": "inbox", "duration_ms": 12.5,
                                "email": "a@b.test", "duration_bad": True},
                       consent=True, session_id="s1"),
        TelemetryEvent("click", {"result": "ok"}, consent=True, session_id="s2"),
    ])
    counter = meter.counters["flowforge_product_event_total"]
    assert [call[0] for call in counter.calls] == [1, 1]
    assert "email" not in counter.calls[0][1]
    histogram = meter.histograms["flowforge_product_duration_ms"]
    assert histogram.calls[0][0] == 12.5
    await sink([])


async def test_install_telemetry_is_separate():
    ff.reset_to_fakes()
    meter = _Meter()
    collector = install_telemetry(OtelTelemetrySink(meter=meter), batch_size=2)
    assert ff.telemetry is collector
    assert await collector.record(TelemetryEvent("a", consent=True)) is True
    assert await collector.record(TelemetryEvent("b", consent=True)) is True
    assert collector.pending == 0
    assert meter.counters["flowforge_product_event_total"].calls


async def test_otel_sink_lazy_import_and_branches(monkeypatch):
    import sys
    import types

    with pytest.raises(ValueError, match="meter_name"):
        OtelTelemetrySink("")

    meter = _Meter()
    fake_metrics = types.ModuleType("opentelemetry.metrics")
    fake_metrics.get_meter = lambda name: meter
    monkeypatch.setitem(sys.modules, "opentelemetry.metrics", fake_metrics)
    sink = OtelTelemetrySink()
    sink._meter = meter  # keep assertions deterministic under coverage import
    await sink([TelemetryEvent("a", {"duration_ms": "bad", "variant": 1},
                               consent=True, session_id="s")])
    await sink([TelemetryEvent("a", {"duration_ms": 1, "surface": {"bad": 1}}, consent=True, session_id="s")])
    await sink([TelemetryEvent("a", {"duration_ms": 2}, consent=True, session_id="s")])
    assert len(meter.counters["flowforge_product_event_total"].calls) == 3
    assert len(meter.histograms["flowforge_product_duration_ms"].calls) == 2
