from __future__ import annotations

import importlib
from collections.abc import AsyncIterator
from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.redis_cache import RedisCacheProvider, create_provider


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expirations: dict[str, int | None] = {}
        self.deleted: list[str] = []
        self.closed = False

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> None:
        self.values[key] = value
        self.expirations[key] = ex

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self.deleted.append(key)
            self.values.pop(key, None)
            self.expirations.pop(key, None)

    async def scan_iter(self, *, match: str) -> AsyncIterator[str]:
        prefix = match.removesuffix("*")
        for key in list(self.values):
            if key.startswith(prefix):
                yield key

    async def aclose(self) -> None:
        self.closed = True


class FailingRedis(FakeRedis):
    async def get(self, key: str) -> str | None:
        raise RuntimeError("redis unavailable")


class RedisModule:
    def __init__(self) -> None:
        self.created_from_url: str | None = None
        self.client = FakeRedis()
        self.Redis = self

    def from_url(self, url: str) -> FakeRedis:
        self.created_from_url = url
        return self.client


@pytest.mark.asyncio
async def test_redis_cache_provider_round_trips_json_values() -> None:
    client = FakeRedis()
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=client)

    await provider.set("key", {"items": [1, 2], "ok": True})

    assert await provider.get("key") == {"items": [1, 2], "ok": True}
    assert client.values["enterpipelite:cache:key"] == '{"items":[1,2],"ok":true}'


@pytest.mark.asyncio
async def test_redis_cache_provider_returns_none_for_missing_key() -> None:
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=FakeRedis())

    assert await provider.get("missing") is None


@pytest.mark.asyncio
async def test_redis_cache_provider_uses_explicit_ttl() -> None:
    client = FakeRedis()
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=client)

    await provider.set("key", "value", ttl_seconds=30)

    assert client.expirations["enterpipelite:cache:key"] == 30


@pytest.mark.asyncio
async def test_redis_cache_provider_uses_default_ttl() -> None:
    client = FakeRedis()
    provider = RedisCacheProvider(
        "cache",
        url_env="REDIS_URL",
        default_ttl_seconds=60,
        client=client,
    )

    await provider.set("key", "value")

    assert client.expirations["enterpipelite:cache:key"] == 60


@pytest.mark.asyncio
async def test_redis_cache_provider_zero_ttl_deletes_value() -> None:
    client = FakeRedis()
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=client)

    await provider.set("key", "value")
    await provider.set("key", "new", ttl_seconds=0)

    assert await provider.get("key") is None
    assert client.deleted == ["enterpipelite:cache:key"]


@pytest.mark.asyncio
async def test_redis_cache_provider_delete_uses_prefix() -> None:
    client = FakeRedis()
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=client)

    await provider.set("key", "value")
    await provider.delete("key")

    assert client.deleted == ["enterpipelite:cache:key"]
    assert await provider.get("key") is None


@pytest.mark.asyncio
async def test_redis_cache_provider_clear_deletes_only_prefixed_keys() -> None:
    client = FakeRedis()
    client.values = {
        "app:key1": "1",
        "app:key2": "2",
        "other:key": "3",
    }
    provider = RedisCacheProvider(
        "cache",
        url_env="REDIS_URL",
        key_prefix="app:",
        client=client,
    )

    await provider.clear()

    assert sorted(client.deleted) == ["app:key1", "app:key2"]
    assert client.values == {"other:key": "3"}


@pytest.mark.asyncio
async def test_redis_cache_provider_connects_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    redis_module = RedisModule()
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/2")
    monkeypatch.setattr(importlib, "import_module", lambda name: redis_module)
    provider = RedisCacheProvider("cache", url_env="REDIS_URL")

    await provider.connect()

    assert redis_module.created_from_url == "redis://localhost:6379/2"
    await provider.close()
    assert redis_module.client.closed is True


@pytest.mark.asyncio
async def test_redis_cache_provider_missing_url_env_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_module = RedisModule()
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(importlib, "import_module", lambda name: redis_module)
    provider = RedisCacheProvider("cache", url_env="REDIS_URL")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_redis_cache_provider_missing_dependency_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", missing_import)
    provider = RedisCacheProvider("cache", url_env="REDIS_URL")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_redis_cache_provider_runtime_failure_is_wrapped() -> None:
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=FailingRedis())

    with pytest.raises(ResourceError):
        await provider.get("key")


@pytest.mark.asyncio
async def test_redis_cache_provider_execute_actions() -> None:
    provider = RedisCacheProvider("cache", url_env="REDIS_URL", client=FakeRedis())

    await provider.execute(ResourceOperation("set"), {"key": "one", "value": {"id": 1}})
    assert await provider.execute(ResourceOperation("get"), {"key": "one"}) == {"id": 1}

    await provider.execute(ResourceOperation("delete"), {"key": "one"})
    assert await provider.get("one") is None

    await provider.set("two", 2)
    await provider.execute(ResourceOperation("clear"), {})
    assert await provider.get("two") is None


def test_redis_cache_provider_factory_accepts_dsn_env_alias() -> None:
    provider = create_provider(
        "cache",
        {"type": "redis_cache", "dsn_env": "REDIS_URL", "ttl_seconds": 30},
    )

    assert provider.url_env == "REDIS_URL"
    assert provider.default_ttl_seconds == 30


def test_redis_cache_provider_factory_requires_env_name() -> None:
    with pytest.raises(ResourceConfigurationError):
        create_provider("cache", {"type": "redis_cache"})
