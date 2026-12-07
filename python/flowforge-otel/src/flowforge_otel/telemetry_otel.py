"""OTel sink for product telemetry (U11)."""

from __future__ import annotations

from typing import Any, Sequence

from .errors import OpenTelemetryNotInstalled
from .telemetry import TelemetryEvent


class OtelTelemetrySink:
    """Emit consented telemetry events as OTel metrics, never raw PII."""

    def __init__(self, meter_name: str = "flowforge.product", *, meter: Any | None = None) -> None:
        if not meter_name:
            raise ValueError("meter_name must be a non-empty string")
        if meter is None:
            try:
                from opentelemetry import metrics as otel_metrics
            except ImportError as exc:  # pragma: no cover - optional SDK
                raise OpenTelemetryNotInstalled("opentelemetry") from exc
            self._meter = otel_metrics.get_meter(meter_name)
        else:
            self._meter = meter
        self._counters: dict[str, Any] = {}
        self._histograms: dict[str, Any] = {}

    def _counter(self, name: str) -> Any:
        if name not in self._counters:
            self._counters[name] = self._meter.create_counter(name)
        return self._counters[name]

    def _histogram(self, name: str) -> Any:
        if name not in self._histograms:
            self._histograms[name] = self._meter.create_histogram(name)
        return self._histograms[name]

    async def __call__(self, events: Sequence[TelemetryEvent]) -> None:
        for event in events:
            attributes: dict[str, Any] = {"event": event.name}
            for key in ("surface", "result", "error_code", "variant", "task_kind"):
                value = event.properties.get(key)
                if isinstance(value, (str, int, float, bool)) or value is None:
                    if value is not None:
                        attributes[key] = value
            self._counter("flowforge_product_event_total").add(1, attributes)
            duration = event.properties.get("duration_ms")
            if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                self._histogram("flowforge_product_duration_ms").record(
                    float(duration), attributes,
                )
