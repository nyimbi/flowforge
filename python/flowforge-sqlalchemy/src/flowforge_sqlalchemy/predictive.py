"""Trained remaining-time prediction with deterministic inference (U14).

The training artifact is a joblib-serialised scikit-learn ElasticNet plus a
JSON metadata sidecar. Inference is pure given the artifact, so replay
produces the same estimate. A heuristic fallback keeps the API usable when
no artifact has been trained.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .intelligence import CaseEvent, predict_remaining_seconds

MODEL_DIR = Path(__file__).resolve().parent / "models" / "remaining_time"
FEATURES = (
    "prefix_length", "elapsed_seconds", "hour_of_day", "day_of_week",
    "variant_frequency",
)
TOP_STATES = 10


@dataclass(frozen=True)
class Prediction:
    seconds: float
    model_version: str
    fallback: bool
    drift: bool = False


def _cases(events: Sequence[CaseEvent]) -> dict[str, list[CaseEvent]]:
    grouped: dict[str, list[CaseEvent]] = {}
    for event in events:
        grouped.setdefault(event.case_id, []).append(event)
    for case_id in grouped:
        grouped[case_id].sort(key=lambda e: (e.occurred_at, e.seq))
    return grouped


def _vocabulary(cases: Mapping[str, list[CaseEvent]]) -> list[str]:
    counts: dict[str, int] = {}
    for trace in cases.values():
        for event in trace:
            counts[event.activity] = counts.get(event.activity, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [name for name, _ in ordered[:TOP_STATES]]


def _variant_frequencies(cases: Mapping[str, list[CaseEvent]]) -> dict[tuple[str, ...], float]:
    counts: dict[tuple[str, ...], int] = {}
    for trace in cases.values():
        signature = tuple(e.activity for e in trace)
        counts[signature] = counts.get(signature, 0) + 1
    total = len(cases) or 1
    return {signature: count / total for signature, count in counts.items()}


def _features(
    trace: Sequence[CaseEvent],
    *,
    vocabulary: Sequence[str],
    variants: Mapping[tuple[str, ...], float],
) -> list[float]:
    first = trace[0].occurred_at
    last = trace[-1].occurred_at
    signature = tuple(e.activity for e in trace)
    values: list[float] = [
        float(len(trace)),
        (last - first).total_seconds(),
        float(last.hour),
        float(last.weekday()),
        variants.get(signature, 0.0),
    ]
    present = {e.activity for e in trace}
    values.extend(1.0 if state in present else 0.0 for state in vocabulary)
    return values


def train_model(
    events: Sequence[CaseEvent],
    *,
    out_dir: Path = MODEL_DIR,
    version: str = "v1",
) -> dict[str, Any]:
    """Train and persist a remaining-time model from completed cases."""
    from joblib import dump
    from sklearn.linear_model import ElasticNet

    cases = _cases(events)
    if len(cases) < 4:
        raise ValueError("need at least four completed cases to train")
    vocabulary = _vocabulary(cases)
    variants = _variant_frequencies(cases)
    ordered_ids = sorted(cases)
    cut = int(len(ordered_ids) * 0.8)
    train_ids, test_ids = ordered_ids[:cut], ordered_ids[cut:]
    train_rows: list[list[float]] = []
    train_targets: list[float] = []
    for case_id in train_ids:
        trace = cases[case_id]
        train_rows.append(_features(trace, vocabulary=vocabulary, variants=variants))
        train_targets.append(math.log1p(max(0.0, (
            trace[-1].occurred_at - trace[0].occurred_at
        ).total_seconds())))
    model = ElasticNet(
        alpha=0.1, l1_ratio=0.5, max_iter=5000, random_state=0,
        selection="cyclic", fit_intercept=True,
    )
    model.fit(train_rows, train_targets)

    errors = []
    for case_id in test_ids:
        trace = cases[case_id]
        predicted = model.predict([_features(
            trace, vocabulary=vocabulary, variants=variants,
        )])[0]
        actual = math.log1p(max(0.0, (
            trace[-1].occurred_at - trace[0].occurred_at
        ).total_seconds()))
        errors.append(abs(predicted - actual))
    mae = sum(errors) / len(errors)

    target = out_dir / version
    target.mkdir(parents=True, exist_ok=True)
    dump(model, target / "model.joblib")
    metadata = {
        "schema_version": 1,
        "model_version": version,
        "feature_order": list(FEATURES) + [f"state:{s}" for s in vocabulary],
        "vocabulary": vocabulary,
        "train_cases": len(train_ids),
        "test_cases": len(test_ids),
        "mae_log_seconds": round(mae, 6),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    body = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode()
    metadata["sha256"] = hashlib.sha256(body).hexdigest()
    (target / "metadata.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    return metadata


def _load(version: str, *, model_dir: Path = MODEL_DIR) -> tuple[Any, dict[str, Any]] | None:
    from joblib import load

    target = model_dir / version
    if not (target / "model.joblib").exists() or not (target / "metadata.json").exists():
        return None
    metadata = json.loads((target / "metadata.json").read_text(encoding="utf-8"))
    return load(target / "model.joblib"), metadata


def predict_remaining_time(
    events: Sequence[CaseEvent],
    *,
    tenant_id: str,
    model_version: str = "v1",
    model_dir: Path = MODEL_DIR,
    now: datetime | None = None,
) -> Prediction:
    """Predict remaining seconds using a trained artifact or heuristic."""
    loaded = _load(model_version, model_dir=model_dir)
    if loaded is None:
        heuristic = predict_remaining_seconds(
            [e.activity for e in events],
            histories={}, default_seconds=3600.0,
        )
        return Prediction(heuristic, model_version, fallback=True)
    model, metadata = loaded
    cases = _cases(events)
    if not cases:
        return Prediction(0.0, model_version, fallback=False)
    vocabulary = metadata["vocabulary"]
    variants: dict[tuple[str, ...], float] = {}
    values = _features(
        next(iter(cases.values())), vocabulary=vocabulary, variants=variants,
    )
    estimate = float(model.predict([values])[0])
    seconds = max(0.0, math.expm1(estimate))
    current = now or datetime.now(timezone.utc)
    recent = [
        event.occurred_at for event in events
        if (current - event.occurred_at).total_seconds() <= 7 * 86400
    ]
    baseline = [
        event.occurred_at for event in events
        if (current - event.occurred_at).total_seconds() > 7 * 86400
    ]
    drift = bool(recent and baseline and (
        len(recent) / len(baseline) > 3 or len(recent) / len(baseline) < 1 / 3
    ))
    return Prediction(seconds, model_version, fallback=False, drift=drift)
