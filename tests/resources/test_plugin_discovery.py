from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources import plugins as plugin_module
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.config import configure_resources, create_provider_from_config
from enterpipelite.resources.plugins import clear_plugin_cache, discover_provider_plugins
from enterpipelite.resources.registry import ResourceRegistry


class FakeProvider(ResourceProvider):
    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        return {"ok": True}


class FakeEntryPoint:
    def __init__(self, name: str = "fake", loaded: object | None = None) -> None:
        self.name = name
        self.value = "external.plugin:factory"
        self._loaded = loaded

    def load(self):
        if self._loaded is not None:
            return self._loaded
        return lambda name, config: FakeProvider(name)


class FakeEntryPoints(list[FakeEntryPoint]):
    def select(self, *, group: str) -> FakeEntryPoints:
        return self


def test_discover_provider_plugins_from_entry_points(monkeypatch) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint()]),
    )

    plugins = discover_provider_plugins()

    assert "fake" in plugins
    assert isinstance(plugins["fake"]("demo", {}), FakeProvider)


def test_configure_resources_uses_discovered_plugin(monkeypatch) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint()]),
    )
    registry = ResourceRegistry()

    configure_resources(registry, {"resources": {"demo": {"type": "fake"}}})

    assert isinstance(registry.get("demo"), FakeProvider)
    clear_plugin_cache()


def test_discovered_legacy_provider_builds_with_default_validation_hook(monkeypatch) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint()]),
    )
    registry = ResourceRegistry()
    configure_resources(registry, {"resources": {"demo": {"type": "fake"}}})

    @get("/plugin", operations=[{"resource": "demo", "action": "read"}])
    async def plugin_endpoint() -> None:
        return None

    EnterPipeApp(resource_registry=registry).build()
    clear_plugin_cache()


def test_resource_plugin_names_are_normalized(monkeypatch) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint(" Custom-Provider ")]),
    )

    plugins = discover_provider_plugins()

    assert set(plugins) == {"custom-provider"}
    clear_plugin_cache()


def test_resource_plugins_cannot_override_builtins(monkeypatch) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([FakeEntryPoint("redis")]),
    )

    with pytest.raises(ResourceConfigurationError) as collision:
        create_provider_from_config("demo", {"type": "redis", "mode": "datasource"})

    assert collision.value.details == {"type": "redis", "source": "entry-point"}
    clear_plugin_cache()


def test_redis_compatibility_factory_preserves_datasource_mode() -> None:
    provider = create_provider_from_config(
        "demo",
        {"type": "redis", "mode": "datasource", "url_env": "TEST_REDIS_URL"},
        include_entry_points=False,
    )

    assert provider.__class__.__name__ == "RedisProvider"


def test_resource_plugin_discovery_uses_cache_and_object_factory(monkeypatch) -> None:
    class PluginObject:
        def create_provider(self, name: str, config: Mapping[str, Any]) -> ResourceProvider:
            return FakeProvider(name)

    clear_plugin_cache()
    entry_points = FakeEntryPoints([FakeEntryPoint("object", PluginObject())])
    monkeypatch.setattr(plugin_module.metadata, "entry_points", lambda: entry_points)

    first = discover_provider_plugins()
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: pytest.fail("cached discovery should not query entry points"),
    )
    second = discover_provider_plugins()

    assert isinstance(first["object"]("demo", {}), FakeProvider)
    assert second == first


@pytest.mark.parametrize(
    ("entry_points", "message"),
    [
        (FakeEntryPoints([FakeEntryPoint(" ")]), "name cannot be empty"),
        (
            FakeEntryPoints([FakeEntryPoint("duplicate"), FakeEntryPoint("duplicate")]),
            "Duplicate EnterPipeLite resource provider plugin",
        ),
        (
            FakeEntryPoints([FakeEntryPoint("invalid", object())]),
            "is not an EnterPipeLite provider factory",
        ),
    ],
)
def test_resource_plugin_discovery_rejects_invalid_entries(
    monkeypatch, entry_points: FakeEntryPoints, message: str
) -> None:
    clear_plugin_cache()
    monkeypatch.setattr(plugin_module.metadata, "entry_points", lambda: entry_points)

    with pytest.raises(RuntimeError, match=message):
        discover_provider_plugins()


def test_resource_plugin_discovery_ignores_legacy_core_entry_points(monkeypatch) -> None:
    clear_plugin_cache()
    legacy = FakeEntryPoint("legacy")
    legacy.value = "enterpipelite.resources.redis:create_provider"
    monkeypatch.setattr(
        plugin_module.metadata,
        "entry_points",
        lambda: FakeEntryPoints([legacy, FakeEntryPoint("external")]),
    )

    assert set(discover_provider_plugins()) == {"external"}
