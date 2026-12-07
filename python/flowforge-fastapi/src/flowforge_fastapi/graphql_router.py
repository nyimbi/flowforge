"""GraphQL query and mutation surface for workflow operations (U29)."""

from __future__ import annotations

from typing import Any

import strawberry
from strawberry.dataloader import DataLoader
from strawberry.fastapi import GraphQLRouter
from fastapi import Request

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


@strawberry.type
class Instance:
    id: str
    def_key: str
    state: str


@strawberry.type
class Task:
    id: str
    status: str
    state: str


@strawberry.input
class FireInput:
    payload: strawberry.scalars.JSON | None = None


@strawberry.input
class ClaimTaskInput:
    expected_version: int


@strawberry.type
class Query:
    @strawberry.field
    async def instance(self, info: strawberry.Info, id: str) -> Instance | None:
        loader = info.context.setdefault(
            "instance_loader",
            make_instance_loader(info.context["store"], info.context["tenant_id"]),
        )
        row = await loader.load(id)
        return Instance(id=row["id"], def_key=row["def_key"], state=row["state"]) if row else None

    @strawberry.field
    async def instances(self, info: strawberry.Info, state: str | None = None) -> list[Instance]:
        rows = await info.context["store"].list_instances(
            tenant_id=info.context["tenant_id"], state=state,
        )
        return [Instance(id=row["id"], def_key=row["def_key"], state=row["state"]) for row in rows]

    @strawberry.field
    async def tasks(self, info: strawberry.Info, status: str = "open") -> list[Task]:
        rows = await info.context["store"].list_tasks(
            tenant_id=info.context["tenant_id"], status=status,
        )
        return [Task(id=row["id"], status=row["status"], state=row["state"]) for row in rows]


@strawberry.type
class Mutation:
    @strawberry.field
    async def fire(self, info: strawberry.Info, instance_id: str, input: FireInput) -> Instance:
        raw_payload = input.payload
        payload = raw_payload if isinstance(raw_payload, dict) else {}
        result = await info.context["store"].fire(
            instance_id, event="fire", tenant_id=info.context["tenant_id"],
            payload=payload,
        )
        return Instance(id=result["id"], def_key=result["def_key"], state=result["state"])

    @strawberry.field
    async def claim_task(
        self, info: strawberry.Info, id: str, input: ClaimTaskInput,
    ) -> Task:
        result = await info.context["store"].claim_task(
            id, expected_version=input.expected_version,
            tenant_id=info.context["tenant_id"],
        )
        return Task(id=result["id"], status=result["status"], state=result["state"])



def build_graphql_router(
    *,
    store: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> GraphQLRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_graphql_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_graphql_router",
    )

    async def context_getter(request: Request) -> dict[str, Any]:
        # GraphQL queries/mutations are served over stateless HTTP; tenant and
        # principal come from the same trusted resolvers as REST routes.
        principal: Principal = await extractor(request)
        tenant_id = await tenants(request, principal)
        return {"tenant_id": tenant_id, "principal": principal, "store": store}

    schema = strawberry.Schema(query=Query, mutation=Mutation)
    return GraphQLRouter(schema, context_getter=context_getter)


def make_instance_loader(store: Any, tenant_id: str) -> DataLoader:
    """Batch instance lookups per request (avoids N+1 in nested selections)."""

    async def batch(keys: list[str]) -> list[Any]:
        rows = await store.get_instances_by_ids(list(keys), tenant_id=tenant_id)
        return [rows.get(key) for key in keys]

    return DataLoader(batch)


__all__ = [
    "ClaimTaskInput", "FireInput", "Instance", "Mutation", "Query",
    "Task", "build_graphql_router", "make_instance_loader",
]
