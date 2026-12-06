"""U5-4: seq-based resync on the instance event stream."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.ports.types import Principal
from flowforge_fastapi import (
    StaticPrincipalExtractor,
    StaticTenantResolver,
    mount_routers,
    reset_state,
)
from flowforge_fastapi.registry import get_registry
from flowforge_fastapi.router_runtime import (
    instance_event_frames,
    instance_event_seq,
    is_terminal_instance_state,
)


def _wd() -> WorkflowDef:
    return WorkflowDef.model_validate({
        "key": "resync", "version": "1.0.0", "subject_kind": "thing",
        "initial_state": "draft",
        "states": [
            {"name": "draft", "kind": "manual_review"},
            {"name": "done", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t1", "from_state": "draft", "to_state": "done", "event": "submit"},
        ],
    })


class _Registry:
    def __init__(self, wd: WorkflowDef | None) -> None:
        self.wd = wd

    def get(self, key: str, version: str) -> WorkflowDef | None:
        return self.wd


class _SeqStore:
    """Replays a scripted history of snapshots to the SSE generator."""

    def __init__(self, instances) -> None:
        self.instances = list(instances)
        self.index = 0

    async def get_for_tenant(self, instance_id: str, tenant_id: str = "default"):
        if self.index >= len(self.instances):
            return self.instances[-1] if self.instances else None
        instance = self.instances[self.index]
        self.index += 1
        return instance


def _instances(wd: WorkflowDef, count: int):
    out = []
    for n in range(1, count + 1):
        inst = new_instance(wd)
        inst.state = "done" if n == count else "draft"
        inst.history = [f"step-{i}" for i in range(n)]
        out.append(inst)
    return out


def _seqs(frames) -> list[int]:
    return [json.loads(frame.split("data: ", 1)[1])["seq"] for frame in frames]


async def test_stream_drops_snapshots_at_or_below_since_seq():
    wd = _wd()
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore(_instances(wd, 6)), registry=_Registry(wd),
            since_seq=5, poll_interval=0, max_polls=8,
        )
    ]
    assert _seqs(frames) == [6]


async def test_stream_without_since_seq_emits_full_history():
    wd = _wd()
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore(_instances(wd, 6)), registry=_Registry(wd),
            since_seq=0, poll_interval=0, max_polls=8,
        )
    ]
    assert _seqs(frames) == [1, 2, 3, 4, 5, 6]


async def test_stream_canary_without_filter_replays_duplicate():
    """Canary: dropping the seq<=stored guard re-emits an already-seen seq."""
    wd = _wd()
    script = _instances(wd, 4)[:3]
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore(script), registry=_Registry(wd),
            since_seq=0, poll_interval=0, max_polls=8,
        )
    ]
    # The repeated terminal snapshot is identical, so payload dedupe already
    # suppresses it; the seq filter is what protects a *changed* old snapshot.
    assert len(frames) == 3
    replay = _instances(wd, 2)[-1]
    replay.history.append("late-old-step")  # old seq, different payload
    script = _instances(wd, 4)[:3] + [replay]
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore(script), registry=_Registry(wd),
            since_seq=0, poll_interval=0, max_polls=8,
        )
    ]
    # still filtered? no: seq 3 <= 0 is false, so it emits — prove the guard
    # is load-bearing by asking for since_seq=3, where it must be dropped.
    filtered = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore(script), registry=_Registry(wd),
            since_seq=3, poll_interval=0, max_polls=8,
        )
    ]
    assert _seqs(frames) == [1, 2, 3, 3]
    assert _seqs(filtered) == []


async def test_stream_returns_when_instance_disappears():
    wd = _wd()
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore([]), registry=_Registry(wd),
            since_seq=0, poll_interval=0, max_polls=8,
        )
    ]
    assert frames == []


async def test_stream_skips_repeated_identical_payload():
    wd = _wd()
    inst = _instances(wd, 2)[0]
    frames = [
        frame
        async for frame in instance_event_frames(
            instance_id="i1", tenant_id="t1",
            store=_SeqStore([inst, inst]), registry=_Registry(wd),
            since_seq=0, poll_interval=0, max_polls=8,
        )
    ]
    assert len(frames) == 1


def test_instance_event_seq_and_terminal_detection():
    wd = _wd()
    inst = new_instance(wd)
    assert instance_event_seq(inst) == 0
    assert not is_terminal_instance_state("draft", wd.key, wd.version, _Registry(wd))
    assert is_terminal_instance_state("done", wd.key, wd.version, _Registry(wd))
    assert is_terminal_instance_state(
        "terminal_fail", wd.key, wd.version, _Registry(wd)
    )


def test_endpoint_since_seq_and_validation():
    reset_state()
    ff.reset_to_fakes()
    wd = _wd()
    get_registry().register(wd)
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
    )
    client = TestClient(app)
    created = client.post(
        "/instances", json={"def_key": wd.key},
        headers={"Idempotency-Key": "since-seq-test"},
    )
    instance_id = created.json()["id"]
    fired = client.post(
        f"/instances/{instance_id}/events", json={"event": "submit"},
        headers={"Idempotency-Key": "since-seq-fire"},
    )
    assert fired.status_code == 200

    full = client.get(f"/instances/{instance_id}/events")
    assert full.status_code == 200 and "event: instance" in full.text
    assert '"seq":' in full.text

    future = client.get(f"/instances/{instance_id}/events?since_seq=9999")
    assert future.status_code == 200 and "event: instance" not in future.text

    bad = client.get(f"/instances/{instance_id}/events?since_seq=-1")
    assert bad.status_code == 422
