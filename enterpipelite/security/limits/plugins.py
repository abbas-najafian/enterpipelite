from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib import metadata
from typing import Any, cast

from .base import RateLimiter

RateLimiterFactory = Callable[[str, Mapping[str, Any]], RateLimiter]
RATE_LIMITER_ENTRY_POINT_GROUP = "enterpipelite.rate_limiters"

_PLUGIN_CACHE: dict[str, RateLimiterFactory] | None = None


def clear_rate_limiter_plugin_cache() -> None:
    global _PLUGIN_CACHE
    _PLUGIN_CACHE = None


def discover_rate_limiter_plugins() -> dict[str, RateLimiterFactory]:
    global _PLUGIN_CACHE
    if _PLUGIN_CACHE is not None:
        return dict(_PLUGIN_CACHE)

    factories: dict[str, RateLimiterFactory] = {}
    selected = metadata.entry_points().select(group=RATE_LIMITER_ENTRY_POINT_GROUP)
    for entry_point in selected:
        plugin_name = entry_point.name.strip().lower()
        if not plugin_name:
            raise RuntimeError("EnterPipeLite rate-limiter plugin has an empty name")
        if plugin_name in factories:
            msg = f"Duplicate EnterPipeLite rate-limiter plugin: {plugin_name}"
            raise RuntimeError(msg)
        factories[plugin_name] = _factory_from_loaded(plugin_name, entry_point.load())

    _PLUGIN_CACHE = factories
    return dict(factories)


def _factory_from_loaded(name: str, loaded: Any) -> RateLimiterFactory:
    if callable(loaded):
        return cast(RateLimiterFactory, loaded)
    create_limiter = getattr(loaded, "create_limiter", None)
    if callable(create_limiter):
        return cast(RateLimiterFactory, create_limiter)
    msg = f"Entry point {name!r} is not an EnterPipeLite rate-limiter factory"
    raise RuntimeError(msg)
