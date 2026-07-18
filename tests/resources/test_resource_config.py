from __future__ import annotations

import json
from pathlib import Path

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources import (
    HttpServiceProvider,
    InMemoryCacheProvider,
    KafkaProvider,
    MySQLProvider,
    PostgresProvider,
    RedisCacheProvider,
    RedisProvider,
    SentryProvider,
    SQLServerProvider,
    configure_resources,
    create_provider_from_config,
    load_resource_config_from_env,
    load_resource_config_from_file,
)
from enterpipelite.resources.registry import ResourceRegistry


def test_configure_multiple_resource_types_from_resources_block() -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {
            "resources": {
                "orders_db": {"type": "postgres", "dsn_env": "ORDERS_DSN"},
                "catalog_db": {"type": "mysql", "dsn_env": "CATALOG_DSN"},
                "legacy_db": {"type": "sqlserver", "dsn_env": "LEGACY_DSN"},
                "billing_api": {
                    "type": "http",
                    "base_url": "https://billing.example.test",
                    "api_key_env": "BILLING_KEY",
                },
                "crm_api": {
                    "type": "http",
                    "base_url": "https://crm.example.test",
                    "api_key_env": "CRM_TOKEN",
                    "api_key_header": "Authorization",
                    "api_key_prefix": "Bearer ",
                },
                "response_cache": {"type": "memory_cache", "ttl_seconds": 60},
                "redis_cache": {"type": "redis_cache", "url_env": "REDIS_URL"},
                "redis_data": {"type": "redis_data", "url_env": "REDIS_URL"},
                "events": {"type": "kafka", "bootstrap_servers_env": "KAFKA_BOOTSTRAP"},
                "error_reporting": {"type": "sentry", "dsn_env": "SENTRY_DSN"},
            },
        },
        include_entry_points=False,
    )

    assert isinstance(registry.get("orders_db"), PostgresProvider)
    assert isinstance(registry.get("catalog_db"), MySQLProvider)
    assert isinstance(registry.get("legacy_db"), SQLServerProvider)
    assert isinstance(registry.get("billing_api"), HttpServiceProvider)
    assert isinstance(registry.get("crm_api"), HttpServiceProvider)
    assert isinstance(registry.get("response_cache"), InMemoryCacheProvider)
    assert isinstance(registry.get("redis_cache"), RedisCacheProvider)
    assert isinstance(registry.get("redis_data"), RedisProvider)
    assert isinstance(registry.get("events"), KafkaProvider)
    assert isinstance(registry.get("error_reporting"), SentryProvider)


@pytest.mark.parametrize(
    "provider_type",
    ["postgres", "postgresql", "mysql", "mssql", "sqlserver"],
)
def test_database_factories_thread_statement_root(provider_type: str, tmp_path: Path) -> None:
    provider = create_provider_from_config(
        "main",
        {"type": provider_type, "dsn_env": "DATABASE_DSN", "statement_root": str(tmp_path)},
        include_entry_points=False,
    )

    assert isinstance(provider, (PostgresProvider, MySQLProvider, SQLServerProvider))
    assert provider.statement_root == tmp_path


@pytest.mark.parametrize("section", ["databases", "webapis", "caches"])
def test_legacy_resource_sections_are_rejected(section: str) -> None:
    with pytest.raises(ResourceConfigurationError) as exc_info:
        configure_resources(
            ResourceRegistry(),
            {section: {"legacy": {"type": "postgres", "dsn_env": "DSN"}}},
            include_entry_points=False,
        )

    assert exc_info.value.details == {"sections": [section]}


@pytest.mark.parametrize("provider_type", ["redis", "redis_cache"])
def test_configure_resources_registers_redis_cache_aliases(provider_type: str) -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {"resources": {"response_cache": {"type": provider_type, "url_env": "REDIS_URL"}}},
        include_entry_points=False,
    )

    assert isinstance(registry.get("response_cache"), RedisCacheProvider)


@pytest.mark.parametrize("provider_type", ["redis_data", "redis_datasource"])
def test_configure_resources_registers_redis_datasource_aliases(provider_type: str) -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {"resources": {"redis_store": {"type": provider_type, "url_env": "REDIS_URL"}}},
        include_entry_points=False,
    )

    assert isinstance(registry.get("redis_store"), RedisProvider)


def test_redis_compat_alias_supports_datasource_mode() -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {
            "resources": {
                "redis_store": {"type": "redis", "mode": "datasource", "url_env": "REDIS_URL"}
            }
        },
        include_entry_points=False,
    )

    assert isinstance(registry.get("redis_store"), RedisProvider)


def test_configure_resources_registers_kafka_provider() -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {"resources": {"events": {"type": "kafka", "bootstrap_servers_env": "KAFKA_BOOTSTRAP"}}},
        include_entry_points=False,
    )

    assert isinstance(registry.get("events"), KafkaProvider)


def test_resources_block_requires_type() -> None:
    with pytest.raises(ResourceConfigurationError):
        configure_resources(
            ResourceRegistry(),
            {"resources": {"x": {}}},
            include_entry_points=False,
        )


def test_configure_resources_rejects_unknown_type() -> None:
    with pytest.raises(ResourceConfigurationError):
        configure_resources(
            ResourceRegistry(),
            {"resources": {"x": {"type": "unknown"}}},
            include_entry_points=False,
        )


def test_load_resource_config_from_env(monkeypatch) -> None:
    monkeypatch.setenv(
        "ENTERPIPE_RESOURCES",
        json.dumps({"resources": {"default": {"type": "memory_cache"}}}),
    )

    config = load_resource_config_from_env()

    assert config is not None
    assert config["resources"]["default"]["type"] == "memory_cache"


def test_load_resource_config_from_file(tmp_path: Path) -> None:
    path = tmp_path / "resources.json"
    path.write_text(
        json.dumps({"resources": {"default": {"type": "memory_cache"}}}),
        encoding="utf-8",
    )

    config = load_resource_config_from_file(path)

    assert config["resources"]["default"]["type"] == "memory_cache"
