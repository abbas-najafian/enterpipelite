from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from enterpipelite.core.exceptions import ResourceConfigurationError

from .base import ResourceProvider
from .cache import create_provider as create_cache_provider
from .http import create_provider as create_http_provider
from .kafka import create_provider as create_kafka_provider
from .mssql import create_provider as create_mssql_provider
from .mysql import create_provider as create_mysql_provider
from .plugins import ProviderFactory, discover_provider_plugins
from .postgres import create_provider as create_postgres_provider
from .redis import create_provider as create_redis_provider
from .redis_cache import create_provider as create_redis_cache_provider
from .registry import ResourceRegistry
from .sentry import create_provider as create_sentry_provider

ProviderConfig = Mapping[str, Any]
ResourceConfig = Mapping[str, Mapping[str, ProviderConfig]]


def create_redis_compat_provider(name: str, config: ProviderConfig) -> ResourceProvider:
    mode = str(config.get("mode", "cache")).lower()
    if mode in {"data", "datasource", "operations", "general"}:
        return create_redis_provider(name, config)
    return create_redis_cache_provider(name, config)


_BUILTIN_FACTORIES: dict[str, ProviderFactory] = {
    "http": create_http_provider,
    "webapi": create_http_provider,
    "postgres": create_postgres_provider,
    "postgresql": create_postgres_provider,
    "mysql": create_mysql_provider,
    "mssql": create_mssql_provider,
    "sqlserver": create_mssql_provider,
    "memory_cache": create_cache_provider,
    "inmemory_cache": create_cache_provider,
    "cache": create_cache_provider,
    "redis": create_redis_compat_provider,
    "redis_cache": create_redis_cache_provider,
    "redis_data": create_redis_provider,
    "redis_datasource": create_redis_provider,
    "kafka": create_kafka_provider,
    "sentry": create_sentry_provider,
}


def load_resource_config_from_env(
    *,
    env_name: str = "ENTERPIPE_RESOURCES",
    file_env_name: str = "ENTERPIPE_RESOURCES_FILE",
) -> ResourceConfig | None:
    raw_config = os.getenv(env_name, "").strip()
    if raw_config:
        return _parse_resource_config(raw_config, source=env_name)

    raw_path = os.getenv(file_env_name, "").strip()
    if raw_path:
        return load_resource_config_from_file(raw_path)
    return None


def load_resource_config_from_file(path: str | Path) -> ResourceConfig:
    file_path = Path(path)
    try:
        raw_config = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ResourceConfigurationError(
            "Resource configuration file cannot be read",
            details={"path": str(file_path)},
        ) from exc
    return _parse_resource_config(raw_config, source=str(file_path))


def _parse_resource_config(raw_config: str, *, source: str) -> ResourceConfig:
    try:
        parsed = json.loads(raw_config)
    except json.JSONDecodeError as exc:
        raise ResourceConfigurationError(
            "Resource configuration must be valid JSON",
            details={"source": source},
        ) from exc
    if not isinstance(parsed, Mapping):
        raise ResourceConfigurationError(
            "Resource configuration must be a JSON object",
            details={"source": source},
        )
    return cast(ResourceConfig, parsed)


def configure_resources(
    registry: ResourceRegistry,
    config: ResourceConfig,
    *,
    include_entry_points: bool = True,
) -> ResourceRegistry:
    """Register resource providers from Python configuration.

    The configuration intentionally stores env-var names such as `dsn_env` and
    `api_key_env`, not secret values.
    """

    legacy_sections = sorted({"databases", "webapis", "caches"}.intersection(config))
    if legacy_sections:
        raise ResourceConfigurationError(
            "Legacy resource configuration sections are not supported; "
            "use the unified resources block",
            details={"sections": legacy_sections},
        )

    factories = _factory_map(discover_provider_plugins() if include_entry_points else None)

    for name, provider_config in config.get("resources", {}).items():
        provider_type = str(provider_config.get("type", "")).lower()
        registry.register(_create_provider(name, provider_type, provider_config, factories))

    return registry


def create_provider_from_config(
    name: str,
    config: ProviderConfig,
    *,
    include_entry_points: bool = True,
) -> ResourceProvider:
    factories = _factory_map(discover_provider_plugins() if include_entry_points else None)
    provider_type = str(config.get("type", "")).lower()
    return _create_provider(name, provider_type, config, factories)


def _factory_map(discovered: Mapping[str, ProviderFactory] | None) -> dict[str, ProviderFactory]:
    factories = dict(_BUILTIN_FACTORIES)
    if discovered is None:
        return factories
    for raw_name, factory in discovered.items():
        name = raw_name.strip().lower()
        if not name:
            raise ResourceConfigurationError("Resource provider factory name cannot be empty")
        if name in _BUILTIN_FACTORIES:
            raise ResourceConfigurationError(
                "Cannot override protected resource provider factory",
                details={"type": name, "source": "entry-point"},
            )
        if name in factories:
            raise ResourceConfigurationError(
                "Duplicate resource provider factory",
                details={"type": name, "source": "entry-point"},
            )
        factories[name] = factory
    return factories


def _create_provider(
    name: str,
    provider_type: str,
    config: ProviderConfig,
    factories: Mapping[str, ProviderFactory],
) -> ResourceProvider:
    if not provider_type:
        raise ResourceConfigurationError(
            "Resource provider type is required",
            details={"resource": name},
        )
    factory = factories.get(provider_type)
    if factory is None:
        raise ResourceConfigurationError(
            "Unknown resource provider type",
            details={"resource": name, "type": provider_type},
        )
    return factory(name, config)
