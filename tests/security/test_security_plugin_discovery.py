from __future__ import annotations

from typing import Any

import pytest

from enterpipelite.security.auth import plugins as auth_plugins
from enterpipelite.security.auth.base import AuthProvider
from enterpipelite.security.limits import plugins as limiter_plugins
from enterpipelite.security.limits.base import RateLimiter
from enterpipelite.security.stores import plugins as store_plugins
from enterpipelite.security.stores.base import ConsumerStore


class FakeEntryPoint:
    def __init__(self, name: str, loaded: object) -> None:
        self.name = name
        self._loaded = loaded

    def load(self) -> object:
        return self._loaded


class FakeEntryPoints(list[FakeEntryPoint]):
    def select(self, *, group: str) -> FakeEntryPoints:
        return self


class FakeAuthProvider(AuthProvider):
    async def authenticate(self, request, requirement):  # type: ignore[no-untyped-def]
        return None


class FakeRateLimiter(RateLimiter):
    async def check(self, request):  # type: ignore[no-untyped-def]
        raise NotImplementedError


class FakeConsumerStore(ConsumerStore):
    async def get_consumer(self, consumer_id):  # type: ignore[no-untyped-def]
        return None

    async def get_credential(self, kind, identifier):  # type: ignore[no-untyped-def]
        return None


@pytest.mark.parametrize(
    ("module", "clear_name", "discover_name", "factory_name", "factory", "provider_type"),
    [
        (
            auth_plugins,
            "clear_auth_provider_plugin_cache",
            "discover_auth_provider_plugins",
            "create_provider",
            lambda name, config: FakeAuthProvider(name),
            FakeAuthProvider,
        ),
        (
            limiter_plugins,
            "clear_rate_limiter_plugin_cache",
            "discover_rate_limiter_plugins",
            "create_limiter",
            lambda name, config: FakeRateLimiter(name),
            FakeRateLimiter,
        ),
        (
            store_plugins,
            "clear_consumer_store_plugin_cache",
            "discover_consumer_store_plugins",
            "create_store",
            lambda name, config: FakeConsumerStore(name),
            FakeConsumerStore,
        ),
    ],
)
def test_security_plugin_discovery_supports_object_factories_and_cache(
    monkeypatch,
    module: Any,
    clear_name: str,
    discover_name: str,
    factory_name: str,
    factory: Any,
    provider_type: type[Any],
) -> None:
    class PluginObject:
        pass

    plugin = PluginObject()
    setattr(plugin, factory_name, factory)
    clear = getattr(module, clear_name)
    discover = getattr(module, discover_name)
    clear()
    monkeypatch.setattr(
        module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint(" Custom-Plugin ", plugin)]),
    )

    first = discover()
    monkeypatch.setattr(
        module.metadata,
        "entry_points",
        lambda: pytest.fail("cached discovery should not query entry points"),
    )
    second = discover()

    assert set(first) == {"custom-plugin"}
    assert isinstance(first["custom-plugin"]("demo", {}), provider_type)
    assert second == first


@pytest.mark.parametrize(
    ("module", "clear_name", "discover_name", "kind"),
    [
        (
            auth_plugins,
            "clear_auth_provider_plugin_cache",
            "discover_auth_provider_plugins",
            "auth provider",
        ),
        (
            limiter_plugins,
            "clear_rate_limiter_plugin_cache",
            "discover_rate_limiter_plugins",
            "rate-limiter",
        ),
        (
            store_plugins,
            "clear_consumer_store_plugin_cache",
            "discover_consumer_store_plugins",
            "consumer store",
        ),
    ],
)
@pytest.mark.parametrize(
    ("entries", "message_fragment"),
    [
        ([FakeEntryPoint(" ", object())], "empty name"),
        (
            [FakeEntryPoint("duplicate", lambda name, config: None)] * 2,
            "Duplicate EnterPipeLite",
        ),
        ([FakeEntryPoint("invalid", object())], "is not an EnterPipeLite"),
    ],
)
def test_security_plugin_discovery_rejects_invalid_entries(
    monkeypatch,
    module: Any,
    clear_name: str,
    discover_name: str,
    kind: str,
    entries: list[FakeEntryPoint],
    message_fragment: str,
) -> None:
    del kind
    getattr(module, clear_name)()
    monkeypatch.setattr(module.metadata, "entry_points", lambda: FakeEntryPoints(entries))

    with pytest.raises(RuntimeError, match=message_fragment):
        getattr(module, discover_name)()
