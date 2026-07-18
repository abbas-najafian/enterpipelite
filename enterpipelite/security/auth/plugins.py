from __future__ import annotations

from collections.abc import Callable
from importlib import metadata
from typing import Any, cast

from .base import AuthProvider

AuthProviderFactory = Callable[..., AuthProvider]
AUTH_PROVIDER_ENTRY_POINT_GROUP = "enterpipelite.auth_providers"

_PLUGIN_CACHE: dict[str, AuthProviderFactory] | None = None


def clear_auth_provider_plugin_cache() -> None:
    global _PLUGIN_CACHE
    _PLUGIN_CACHE = None


def discover_auth_provider_plugins() -> dict[str, AuthProviderFactory]:
    global _PLUGIN_CACHE
    if _PLUGIN_CACHE is not None:
        return dict(_PLUGIN_CACHE)

    factories: dict[str, AuthProviderFactory] = {}
    selected = metadata.entry_points().select(group=AUTH_PROVIDER_ENTRY_POINT_GROUP)
    for entry_point in selected:
        plugin_name = entry_point.name.strip().lower()
        if not plugin_name:
            raise RuntimeError("EnterPipeLite auth provider plugin has an empty name")
        if plugin_name in factories:
            msg = f"Duplicate EnterPipeLite auth provider plugin: {plugin_name}"
            raise RuntimeError(msg)
        factories[plugin_name] = _factory_from_loaded(plugin_name, entry_point.load())

    _PLUGIN_CACHE = factories
    return dict(factories)


def _factory_from_loaded(name: str, loaded: Any) -> AuthProviderFactory:
    if callable(loaded):
        return cast(AuthProviderFactory, loaded)
    create_provider = getattr(loaded, "create_provider", None)
    if callable(create_provider):
        return cast(AuthProviderFactory, create_provider)
    msg = f"Entry point {name!r} is not an EnterPipeLite auth provider factory"
    raise RuntimeError(msg)
