from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib import metadata
from typing import Any, cast

from .base import ConsumerStore

ConsumerStoreFactory = Callable[[str, Mapping[str, Any]], ConsumerStore]
CONSUMER_STORE_ENTRY_POINT_GROUP = "enterpipelite.consumer_stores"

_PLUGIN_CACHE: dict[str, ConsumerStoreFactory] | None = None


def clear_consumer_store_plugin_cache() -> None:
    global _PLUGIN_CACHE
    _PLUGIN_CACHE = None


def discover_consumer_store_plugins() -> dict[str, ConsumerStoreFactory]:
    global _PLUGIN_CACHE
    if _PLUGIN_CACHE is not None:
        return dict(_PLUGIN_CACHE)

    factories: dict[str, ConsumerStoreFactory] = {}
    selected = metadata.entry_points().select(group=CONSUMER_STORE_ENTRY_POINT_GROUP)
    for entry_point in selected:
        plugin_name = entry_point.name.strip().lower()
        if not plugin_name:
            raise RuntimeError("EnterPipeLite consumer store plugin has an empty name")
        if plugin_name in factories:
            msg = f"Duplicate EnterPipeLite consumer store plugin: {plugin_name}"
            raise RuntimeError(msg)
        factories[plugin_name] = _factory_from_loaded(plugin_name, entry_point.load())

    _PLUGIN_CACHE = factories
    return dict(factories)


def _factory_from_loaded(name: str, loaded: Any) -> ConsumerStoreFactory:
    if callable(loaded):
        return cast(ConsumerStoreFactory, loaded)
    create_store = getattr(loaded, "create_store", None)
    if callable(create_store):
        return cast(ConsumerStoreFactory, create_store)
    msg = f"Entry point {name!r} is not an EnterPipeLite consumer store factory"
    raise RuntimeError(msg)
