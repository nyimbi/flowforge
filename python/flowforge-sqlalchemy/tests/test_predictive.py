"""U14: trained remaining-time model with deterministic inference."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from flowforge_sqlalchemy.intelligence import CaseEvent
from flowforge_sqlalchemy.predictive import (
    FEATURES,
    MODEL_DIR,
    Prediction,
    _load,
    predict_remaining_time,
    train_model,
)

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _cases(count: int = 12) -> list[CaseEvent]:
    events = []
    for case_no in range(count):
        start = BASE + timedelta(days=case_no)
        states = ["start", "review", "closed"] if case_no % 2 == 0 else ["start", "reject"]
        for seq, state in enumerate(states):
            events.append(CaseEvent(
                case_id=f"c{case_no}", activity=state,
                occurred_at=start + timedelta(hours=seq + 1), seq=seq,
            ))
    return events


def test_train_and_infer(tmp_path):
    metadata = train_model(_cases(), out_dir=tmp_path)
    assert metadata["schema_version"] == 1
    assert metadata["feature_order"][:5] == list(FEATURES)
    assert metadata["train_cases"] + metadata["test_cases"] == 12
    assert metadata["mae_log_seconds"] >= 0
    raw = json.dumps({k: v for k, v in metadata.items() if k != "sha256"},
                     sort_keys=True, separators=(",", ":")).encode()
    assert metadata["sha256"] == hashlib.sha256(raw).hexdigest()

    target = tmp_path / "v1"
    assert (target / "model.joblib").exists() and (target / "metadata.json").exists()
    result = predict_remaining_time(
        _cases()[:2], tenant_id="t1", model_dir=tmp_path, now=BASE,
    )
    assert result.model_version == "v1" and result.fallback is False
    assert result.seconds >= 0


def test_fallback_and_empty_predictions():
    result = predict_remaining_time(
        _cases()[:2], tenant_id="t1", model_dir=MODEL_DIR / "__missing__",
    )
    assert result == Prediction(3600.0, "v1", fallback=True)
    assert _load("missing", model_dir=MODEL_DIR / "__missing__") is None


def test_drift_detection(tmp_path):
    train_model(_cases(), out_dir=tmp_path)
    old = [CaseEvent("old", "start", BASE - timedelta(days=100)),
           CaseEvent("old", "closed", BASE - timedelta(days=100, hours=-1))]
    recent = [CaseEvent("new", "start", BASE), CaseEvent("new", "closed", BASE + timedelta(minutes=1))]
    flagged = predict_remaining_time(
        old + recent * 8, tenant_id="t1", model_dir=tmp_path, now=BASE,
    )
    assert flagged.drift is True


def test_training_validation(tmp_path):
    with pytest.raises(ValueError, match="at least four"):
        train_model(_cases(2), out_dir=tmp_path)


def test_feature_helpers_and_load(tmp_path):
    from flowforge_sqlalchemy.predictive import _cases as group_cases, _features, _variant_frequencies, _vocabulary

    cases = group_cases(_cases(6))
    vocab = _vocabulary(cases)
    variants = _variant_frequencies(cases)
    assert vocab and all(value > 0 for value in variants.values())
    values = _features(cases["c0"], vocabulary=vocab, variants=variants)
    assert len(values) == len(FEATURES) + len(vocab)
    assert values[0] == 3.0
    assert sum(values[5:]) == 3.0
    train_model(_cases(), out_dir=tmp_path)
    loaded = _load("v1", model_dir=tmp_path)
    assert loaded is not None and loaded[1]["feature_order"]


def test_empty_events_with_artifact(tmp_path):
    train_model(_cases(), out_dir=tmp_path)
    result = predict_remaining_time([], tenant_id="t1", model_dir=tmp_path)
    assert result == Prediction(0.0, "v1", fallback=False)
