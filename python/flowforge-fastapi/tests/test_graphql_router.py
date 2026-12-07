"""U29: GraphQL queries and mutations over stateless HTTP."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.graphql_router import build_graphql_router, make_instance_loader


class _Store:
    def __init__(self):
        self.batch_calls = 0
        self.rows = {
            "i1": {"id": "i1", "def_key": "d", "state": "review"},
        }
        self.claimed = []

    async def get_instances_by_ids(self, ids, *, tenant_id):
        self.batch_calls += 1
        assert tenant_id == "t1"
        return {key: self.rows.get(key) for key in ids}

    async def list_instances(self, *, tenant_id, state=None):
        assert tenant_id == "t1"
        rows = list(self.rows.values())
        return [row for row in rows if state is None or row["state"] == state]

    async def list_tasks(self, *, tenant_id, status):
        assert tenant_id == "t1"
        return [{"id": "t1", "status": status, "state": "review"}]

    async def fire(self, instance_id, *, event, tenant_id, payload):
        assert tenant_id == "t1" and event == "fire"
        return {**self.rows[instance_id], "state": "done"}

    async def claim_task(self, task_id, *, expected_version, tenant_id):
        assert tenant_id == "t1" and expected_version == 1
        self.claimed.append(task_id)
        return {"id": task_id, "status": "claimed", "state": "review"}


def _client():
    store = _Store()
    app = FastAPI()
    app.include_router(build_graphql_router(
        store=store,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ), prefix="/graphql")
    return TestClient(app), store


def _query(client, query):
    return client.post("/graphql", json={"query": query}).json()


def test_queries_and_mutations():
    client, store = _client()
    result = _query(client, "{ instance(id: \"i1\") { id defKey state } }")
    assert result["data"]["instance"] == {"id": "i1", "defKey": "d", "state": "review"}
    assert store.batch_calls == 1
    assert _query(client, "{ instances(state: \"review\") { id } }")["data"]["instances"] == [{"id": "i1"}]
    assert _query(client, "{ tasks(status: \"open\") { id status } }")["data"]["tasks"] == [
        {"id": "t1", "status": "open"},
    ]
    fired = _query(client, "mutation { fire(instanceId: \"i1\", input: {payload: {}}) { state } }")
    assert fired["data"]["fire"]["state"] == "done"
    claimed = _query(client, "mutation { claimTask(id: \"t1\", input: {expectedVersion: 1}) { status } }")
    assert claimed["data"]["claimTask"]["status"] == "claimed"
    assert store.claimed == ["t1"]


def test_dataloader_batching():
    store = _Store()
    loader = make_instance_loader(store, "t1")
    async def run():
        return await asyncio.gather(loader.load("i1"), loader.load("missing"))

    results = asyncio.run(run())
    assert results[0]["id"] == "i1" and results[1] is None
    assert store.batch_calls == 1
