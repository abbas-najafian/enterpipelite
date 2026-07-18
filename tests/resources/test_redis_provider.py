from __future__ import annotations

import importlib
from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.redis import RedisProvider, create_provider


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.hashes: dict[str, dict[str, Any]] = {}
        self.lists: dict[str, list[Any]] = {}
        self.expirations: dict[str, int] = {}
        self.published: list[tuple[str, Any]] = []
        self.closed = False

    async def get(self, key: str) -> Any:
        return self.values.get(key)

    async def set(self, key: str, value: Any, *, ex: int | None = None) -> None:
        self.values[key] = value
        if ex is not None:
            self.expirations[key] = ex

    async def delete(self, key: str) -> int:
        existed = key in self.values
        self.values.pop(key, None)
        self.hashes.pop(key, None)
        self.lists.pop(key, None)
        return int(existed)

    async def exists(self, key: str) -> int:
        return int(key in self.values or key in self.hashes or key in self.lists)

    async def expire(self, key: str, ttl: int) -> bool:
        self.expirations[key] = ttl
        return True

    async def incrby(self, key: str, amount: int) -> int:
        self.values[key] = int(self.values.get(key, 0)) + amount
        return int(self.values[key])

    async def decrby(self, key: str, amount: int) -> int:
        self.values[key] = int(self.values.get(key, 0)) - amount
        return int(self.values[key])

    async def hget(self, key: str, field: str) -> Any:
        return self.hashes.get(key, {}).get(field)

    async def hset(self, key: str, field: str, value: Any) -> int:
        self.hashes.setdefault(key, {})[field] = value
        return 1

    async def hgetall(self, key: str) -> dict[str, Any]:
        return self.hashes.get(key, {})

    async def lpush(self, key: str, *values: Any) -> int:
        self.lists.setdefault(key, [])[:0] = list(values)
        return len(self.lists[key])

    async def rpush(self, key: str, *values: Any) -> int:
        self.lists.setdefault(key, []).extend(values)
        return len(self.lists[key])

    async def lrange(self, key: str, start: int, stop: int) -> list[Any]:
        values = self.lists.get(key, [])
        end = None if stop == -1 else stop + 1
        return values[start:end]

    async def publish(self, channel: str, message: Any) -> int:
        self.published.append((channel, message))
        return 2

    async def aclose(self) -> None:
        self.closed = True


class FailingRedis(FakeRedis):
    async def get(self, key: str) -> Any:
        raise RuntimeError("redis unavailable")


class RedisModule:
    def __init__(self) -> None:
        self.client = FakeRedis()
        self.created_from_url: str | None = None
        self.Redis = self

    def from_url(self, url: str) -> FakeRedis:
        self.created_from_url = url
        return self.client


@pytest.mark.asyncio
async def test_redis_provider_get_set_round_trips_json_with_prefix() -> None:
    client = FakeRedis()
    provider = RedisProvider("redis", url_env="REDIS_URL", key_prefix="app:", client=client)

    await provider.execute(
        ResourceOperation("set"),
        {"key": "profile:1", "value": {"name": "Ada"}, "ttl_seconds": 30},
    )

    assert client.values["app:profile:1"] == '{"name":"Ada"}'
    assert client.expirations["app:profile:1"] == 30
    assert await provider.execute(ResourceOperation("get"), {"key": "profile:1"}) == {"name": "Ada"}


@pytest.mark.asyncio
async def test_redis_provider_delete_exists_expire_incr_decr() -> None:
    client = FakeRedis()
    provider = RedisProvider("redis", url_env="REDIS_URL", client=client)

    await provider.execute(ResourceOperation("set"), {"key": "counter", "value": 1})
    assert await provider.execute(ResourceOperation("exists"), {"key": "counter"}) is True
    assert (
        await provider.execute(ResourceOperation("expire"), {"key": "counter", "ttl": 10}) is True
    )
    assert await provider.execute(ResourceOperation("incr"), {"key": "counter", "amount": 2}) == 3
    assert await provider.execute(ResourceOperation("decr"), {"key": "counter"}) == 2
    assert await provider.execute(ResourceOperation("delete"), {"key": "counter"}) == {"deleted": 1}


@pytest.mark.asyncio
async def test_redis_provider_hash_operations() -> None:
    provider = RedisProvider("redis", url_env="REDIS_URL", client=FakeRedis())

    assert await provider.execute(
        ResourceOperation("hset"), {"key": "profile", "field": "name", "value": "Ada"}
    ) == {"fields_set": 1}
    assert (
        await provider.execute(ResourceOperation("hget"), {"key": "profile", "field": "name"})
        == "Ada"
    )
    assert await provider.execute(ResourceOperation("hgetall"), {"key": "profile"}) == {
        "name": "Ada"
    }


@pytest.mark.asyncio
async def test_redis_provider_list_and_publish_operations() -> None:
    client = FakeRedis()
    provider = RedisProvider("redis", url_env="REDIS_URL", client=client)

    assert await provider.execute(
        ResourceOperation("rpush"), {"key": "queue", "values": [1, 2]}
    ) == {"length": 2}
    assert await provider.execute(ResourceOperation("lpush"), {"key": "queue", "value": 0}) == {
        "length": 3
    }
    assert await provider.execute(
        ResourceOperation("lrange"), {"key": "queue", "start": 0, "stop": -1}
    ) == [
        0,
        1,
        2,
    ]
    assert await provider.execute(
        ResourceOperation("publish"), {"channel": "events", "message": {"id": 1}}
    ) == {"subscribers": 2}
    assert client.published == [("events", '{"id":1}')]


@pytest.mark.asyncio
async def test_redis_provider_connects_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    redis_module = RedisModule()
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/1")
    monkeypatch.setattr(importlib, "import_module", lambda name: redis_module)
    provider = RedisProvider("redis", url_env="REDIS_URL")

    await provider.connect()

    assert redis_module.created_from_url == "redis://localhost:6379/1"
    await provider.close()
    assert redis_module.client.closed is True


@pytest.mark.asyncio
async def test_redis_provider_missing_env_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(importlib, "import_module", lambda name: RedisModule())
    provider = RedisProvider("redis", url_env="REDIS_URL")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_redis_provider_missing_dependency_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", missing_import)
    provider = RedisProvider("redis", url_env="REDIS_URL")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_redis_provider_runtime_error_is_wrapped() -> None:
    provider = RedisProvider("redis", url_env="REDIS_URL", client=FailingRedis())

    with pytest.raises(ResourceError):
        await provider.execute(ResourceOperation("get"), {"key": "x"})


def test_redis_provider_factory_accepts_dsn_env_alias() -> None:
    provider = create_provider("redis", {"type": "redis_data", "dsn_env": "REDIS_URL"})

    assert provider.url_env == "REDIS_URL"


def test_redis_provider_factory_requires_env_name() -> None:
    with pytest.raises(ResourceConfigurationError):
        create_provider("redis", {"type": "redis_data"})
