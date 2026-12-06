"""Privacy-safe telemetry, funnel/heatmap aggregation and SUS scoring."""

from __future__ import annotations

import pytest

from flowforge_otel.telemetry import (
    PrivacyFilter,
    SusAnswer,
    TelemetryCollector,
    TelemetryEvent,
    funnel_counts,
    heatmap_bins,
    sus_grade,
    sus_score,
)


@pytest.mark.asyncio
async def test_privacy_filter_and_collection():
    batches = []

    async def sink(events):
        batches.append(list(events))

    collector = TelemetryCollector(sink, batch_size=2)
    assert await collector.record(TelemetryEvent("view", consent=False, session_id="u1")) is False
    assert await collector.record(TelemetryEvent(
        "view", {"surface": "inbox", "email": "a@b.test", "note": "x" * 100,
                 "duration_ms": 12, "weird": object()},
        consent=True, session_id="u1",
    )) is True
    assert await collector.flush() == 1
    sent = batches[0][0]
    assert sent.properties == {"surface": "inbox", "duration_ms": 12}
    assert sent.session_id and "u1" not in sent.session_id

    with pytest.raises(ValueError):
        TelemetryCollector(sink, batch_size=0)
    assert await TelemetryCollector(sink).flush() == 0


@pytest.mark.asyncio
async def test_batch_auto_flush_and_no_session_hash():
    seen = []

    async def sink(events):
        seen.append(len(events))

    collector = TelemetryCollector(sink, batch_size=2)
    await collector.record(TelemetryEvent("a", consent=True))
    await collector.record(TelemetryEvent("b", consent=True))
    assert seen == [2]
    assert PrivacyFilter().apply(TelemetryEvent("c", consent=True)).session_id == ""
    filtered = PrivacyFilter().apply(TelemetryEvent(
        "d", {"duration_ms": object(), "variant": "x" * 100}, consent=True,
    ))
    assert filtered is not None and filtered.properties == {}
    assert await collector.flush() == 0


def test_funnel_and_heatmap():
    events = [
        TelemetryEvent("view", session_id="s1"),
        TelemetryEvent("click", session_id="s1"),
        TelemetryEvent("view", session_id="s2"),
        TelemetryEvent("click", session_id=""),
        TelemetryEvent("other", session_id="s3"),
    ]
    assert funnel_counts(events, ["view", "click", "done"]) == [
        {"step": "view", "sessions": 2, "cumulative": 2},
        {"step": "click", "sessions": 1, "cumulative": 2},
        {"step": "done", "sessions": 0, "cumulative": 2},
    ]
    points = [
        TelemetryEvent("point", {"grid_x": 1.9, "grid_y": 2.1}),
        TelemetryEvent("point", {"grid_x": 1.2, "grid_y": 2.8}),
        TelemetryEvent("point", {"grid_x": "bad", "grid_y": 2}),
    ]
    assert heatmap_bins(points, columns=5, rows=5) == {(1, 2): 2}
    assert heatmap_bins([]) == {}
    with pytest.raises(ValueError):
        heatmap_bins(points, columns=0)


def test_sus_scoring_and_validation():
    assert sus_score([5, 1, 5, 1, 5, 1, 5, 1, 5, 1]) == 100.0
    assert sus_score([1] * 10) == 50.0
    assert sus_grade(100) == "excellent"
    assert sus_grade(75) == "good"
    assert sus_grade(60) == "okay"
    assert sus_grade(10) == "poor"
    with pytest.raises(ValueError):
        sus_score([3] * 9)
    with pytest.raises(ValueError):
        sus_score([0] * 10)
    survey = SusAnswer(answers=[3] * 10, surface="inbox")
    assert sus_score(survey.answers) == 50.0
