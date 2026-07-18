from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient

from enterpipelite import (
    AuthRequirement,
    EndpointResult,
    EnterPipeApp,
    InMemoryCacheProvider,
    Principal,
    RedisCacheProvider,
    get,
    post,
)
from enterpipelite.core.context import RequestContext
from enterpipelite.resources import HttpServiceProvider
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import AuthProvider, SecurityRegistry


class HeaderAuthProvider(AuthProvider):
    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        consumer_id = request.headers.get("X-Consumer-ID")
        if consumer_id is None:
            return None
        return Principal(
            subject=consumer_id,
            provider=self.name,
            consumer_id=consumer_id,
            cache_partition=f"consumer:{consumer_id}",
        )


class CountingProvider(ResourceProvider):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.calls = 0

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        self.calls += 1
        return {"calls": self.calls}


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> None:
        self.values[key] = value

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self.values.pop(key, None)


def test_cached_endpoint_executes_handler_once() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @get("/counter", cache=True)
    async def counter() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"calls": calls}

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    first = client.get("/counter")
    second = client.get("/counter")

    assert first.json()["data"] == {"calls": 1}
    assert first.json()["meta"]["cache_hit"] is False
    assert second.json()["data"] == {"calls": 1}
    assert second.json()["meta"]["cache_hit"] is True
    assert calls == 1


def test_redis_cached_endpoint_executes_handler_once() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(
        RedisCacheProvider("default", url_env="REDIS_URL", client=FakeRedis())
    )
    calls = 0

    @get("/redis-counter", cache=True)
    async def counter() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"calls": calls}

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    first = client.get("/redis-counter")
    second = client.get("/redis-counter")

    assert first.json()["data"] == {"calls": 1}
    assert first.json()["meta"]["cache_hit"] is False
    assert second.json()["data"] == {"calls": 1}
    assert second.json()["meta"]["cache_hit"] is True
    assert calls == 1


def test_cache_key_varies_by_path_parameter() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @get("/items/{item_id}", cache={"key_fields": "item_id"})
    async def read_item(item_id: int) -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"item_id": item_id, "calls": calls}

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    assert client.get("/items/1").json()["data"] == {"item_id": 1, "calls": 1}
    assert client.get("/items/2").json()["data"] == {"item_id": 2, "calls": 2}
    assert client.get("/items/1").json()["data"] == {"item_id": 1, "calls": 1}


def test_cache_key_fields_support_nested_body_paths() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @post(
        "/search",
        body={"category": str, "page": int},
        cache={"key_fields": ["payload.category"]},
    )
    async def search(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"payload": payload, "calls": calls}

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    first = client.post("/search", json={"category": "books", "page": 1}).json()
    second = client.post("/search", json={"category": "books", "page": 99}).json()

    assert first["data"] == {"payload": {"category": "books", "page": 1}, "calls": 1}
    assert second["data"] == first["data"]
    assert second["meta"]["cache_hit"] is True


def test_cache_hit_skips_resource_operations() -> None:
    resource_registry = ResourceRegistry()
    cache = InMemoryCacheProvider("default")
    provider = CountingProvider("counter_resource")
    resource_registry.register(cache)
    resource_registry.register(provider)

    @get(
        "/operation",
        cache=True,
        operations=[{"resource": "counter_resource", "action": "read", "result_name": "result"}],
    )
    async def operation(result: dict[str, int]) -> dict[str, int]:
        return result

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    assert client.get("/operation").json()["data"] == {"calls": 1}
    assert client.get("/operation").json()["data"] == {"calls": 1}
    assert provider.calls == 1


def test_endpoint_result_status_code_is_cached() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @post("/created", cache=True)
    async def created() -> EndpointResult:
        nonlocal calls
        calls += 1
        return EndpointResult({"calls": calls}, status_code=201)

    client = TestClient(EnterPipeApp(resource_registry=resource_registry).build())

    first = client.post("/created")
    second = client.post("/created")

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["data"] == {"calls": 1}
    assert second.json()["meta"]["cache_hit"] is True


def test_missing_cache_provider_returns_configuration_error() -> None:
    @get("/cached", cache=True)
    async def cached() -> dict[str, bool]:
        return {"ok": True}

    response = TestClient(
        EnterPipeApp(resource_registry=ResourceRegistry(), validate_resources=False).build()
    ).get("/cached")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "resource_configuration_error"


def test_wrong_cache_provider_type_returns_configuration_error() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(HttpServiceProvider("default", base_url="https://example.test"))

    @get("/cached", cache=True)
    async def cached() -> dict[str, bool]:
        return {"ok": True}

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/cached")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "resource_configuration_error"


def test_authenticated_cache_varies_by_consumer() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    security_registry = SecurityRegistry()
    security_registry.auth.register(HeaderAuthProvider("test-auth"))
    calls = 0

    @get("/secure-cache", auth={"provider": "test-auth"}, cache=True)
    async def secure_cache() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"calls": calls}

    client = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    )

    assert client.get("/secure-cache", headers={"X-Consumer-ID": "one"}).json()["data"] == {
        "calls": 1
    }
    assert client.get("/secure-cache", headers={"X-Consumer-ID": "two"}).json()["data"] == {
        "calls": 2
    }
    assert client.get("/secure-cache", headers={"X-Consumer-ID": "one"}).json()["data"] == {
        "calls": 1
    }
