from __future__ import annotations

import asyncio

import pytest

from enterpipelite.resources import InMemoryCacheProvider, configure_resources
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.registry import ResourceRegistry


@pytest.mark.asyncio
async def test_in_memory_cache_provider_returns_stored_value() -> None:
    provider = InMemoryCacheProvider("cache")

    assert await provider.get("missing") is None

    await provider.set("key", {"value": 1})

    assert await provider.get("key") == {"value": 1}


@pytest.mark.asyncio
async def test_in_memory_cache_provider_expires_values() -> None:
    provider = InMemoryCacheProvider("cache")

    await provider.set("key", "value", ttl_seconds=0)

    assert await provider.get("key") is None


@pytest.mark.asyncio
async def test_in_memory_cache_provider_uses_default_ttl() -> None:
    provider = InMemoryCacheProvider("cache", default_ttl_seconds=1)

    await provider.set("key", "value")

    assert await provider.get("key") == "value"


@pytest.mark.asyncio
async def test_in_memory_cache_provider_execute_actions() -> None:
    provider = InMemoryCacheProvider("cache")

    await provider.execute(ResourceOperation("set"), {"key": "one", "value": {"id": 1}})
    assert await provider.execute(ResourceOperation("get"), {"key": "one"}) == {"id": 1}

    await provider.execute(ResourceOperation("delete"), {"key": "one"})
    assert await provider.get("one") is None

    await provider.set("two", 2)
    await provider.execute(ResourceOperation("clear"), {})
    assert await provider.get("two") is None


@pytest.mark.asyncio
async def test_in_memory_cache_provider_evicts_oldest_entry() -> None:
    provider = InMemoryCacheProvider("cache", max_entries=1)

    await provider.set("old", "old")
    await asyncio.sleep(0)
    await provider.set("new", "new")

    assert await provider.get("old") is None
    assert await provider.get("new") == "new"


def test_configure_resources_registers_cache_provider() -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {"resources": {"default": {"type": "memory_cache", "ttl_seconds": 60}}},
        include_entry_points=False,
    )

    assert isinstance(registry.get("default"), InMemoryCacheProvider)
