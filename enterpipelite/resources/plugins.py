from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib import metadata
from typing import Any, Protocol, cast

from .base import ResourceProvider

ProviderFactory = Callable[[str, Mapping[str, Any]], ResourceProvider]
ENTRY_POINT_GROUP = "enterpipelite.resource_providers"


class ResourceProviderPlugin(Protocol):
    provider_type: str

    def create_provider(self, name: str, config: Mapping[str, Any]) -> ResourceProvider:
        """Create a named provider from plugin-specific configuration."""


_PLUGIN_CACHE: dict[str, ProviderFactory] | None = None


def clear_plugin_cache() -> None:
    global _PLUGIN_CACHE
    _PLUGIN_CACHE = None


def discover_provider_plugins() -> dict[str, ProviderFactory]:
    global _PLUGIN_CACHE
    if _PLUGIN_CACHE is not None:
        return dict(_PLUGIN_CACHE)

    factories: dict[str, ProviderFactory] = {}
    selected = metadata.entry_points().select(group=ENTRY_POINT_GROUP)
    for entry_point in selected:
        value = str(getattr(entry_point, "value", ""))
        if value.startswith("enterpipelite.resources."):
            # Ignore entry points from older core distributions. Built-ins are protected and
            # registered internally; current releases no longer publish these entry points.
            continue
        name = _plugin_name(entry_point.name)
        loaded = entry_point.load()
        factory = _factory_from_loaded(name, loaded)
        if name in factories:
            msg = f"Duplicate EnterPipeLite resource provider plugin: {name}"
            raise RuntimeError(msg)
        factories[name] = factory

    _PLUGIN_CACHE = factories
    return dict(factories)


def _plugin_name(name: str) -> str:
    normalized = name.strip().lower()
    if not normalized:
        raise RuntimeError("EnterPipeLite resource provider plugin name cannot be empty")
    return normalized


def _factory_from_loaded(name: str, loaded: Any) -> ProviderFactory:
    if callable(loaded):
        return cast(ProviderFactory, loaded)
    create_provider = getattr(loaded, "create_provider", None)
    if callable(create_provider):
        return cast(ProviderFactory, create_provider)
    msg = f"Entry point {name!r} is not an EnterPipeLite provider factory"
    raise RuntimeError(msg)
