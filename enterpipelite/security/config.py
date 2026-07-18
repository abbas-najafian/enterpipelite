from __future__ import annotations

import inspect
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypeVar, cast

from enterpipelite.core.exceptions import SecurityConfigurationError

from .auth.base import AuthProvider
from .auth.plugins import AuthProviderFactory, discover_auth_provider_plugins
from .limits.base import RateLimiter
from .limits.plugins import RateLimiterFactory, discover_rate_limiter_plugins
from .registry import SecurityRegistry
from .stores.base import ConsumerStore
from .stores.plugins import ConsumerStoreFactory, discover_consumer_store_plugins

ComponentConfig = Mapping[str, Any]
SecurityConfig = Mapping[str, Any]
FactoryT = TypeVar("FactoryT")


def _environment_store_factory(name: str, config: ComponentConfig) -> ConsumerStore:
    from .stores.environment import create_store

    return create_store(name, config)


def _redis_store_factory(name: str, config: ComponentConfig) -> ConsumerStore:
    from .stores.redis import create_store

    return create_store(name, config)


def _api_key_auth_factory(name: str, config: ComponentConfig, stores: Any) -> AuthProvider:
    from .auth.api_key import create_provider

    return create_provider(name, config, stores)


def _jwt_auth_factory(name: str, config: ComponentConfig, stores: Any) -> AuthProvider:
    from .auth.jwt import create_provider

    return create_provider(name, config, stores)


def _oidc_auth_factory(name: str, config: ComponentConfig, stores: Any) -> AuthProvider:
    from .auth.oidc import create_provider

    return create_provider(name, config, stores)


def _memory_limiter_factory(name: str, config: ComponentConfig) -> RateLimiter:
    from .limits.memory import create_limiter

    return create_limiter(name, config)


def _redis_limiter_factory(name: str, config: ComponentConfig) -> RateLimiter:
    from .limits.redis import create_limiter

    return create_limiter(name, config)


_PROTECTED_AUTH_FACTORIES: dict[str, AuthProviderFactory] = {
    "api_key": _api_key_auth_factory,
    "jwt": _jwt_auth_factory,
    "oidc": _oidc_auth_factory,
    "oauth2": _oidc_auth_factory,
}
_PROTECTED_STORE_FACTORIES: dict[str, ConsumerStoreFactory] = {
    "env": _environment_store_factory,
    "environment": _environment_store_factory,
    "redis": _redis_store_factory,
}
_PROTECTED_LIMITER_FACTORIES: dict[str, RateLimiterFactory] = {
    "in_memory": _memory_limiter_factory,
    "memory": _memory_limiter_factory,
    "redis": _redis_limiter_factory,
}
_INLINE_SECRET_FIELDS = {
    "api-key",
    "api_key",
    "apikey",
    "client_secret",
    "pepper",
    "private_key",
    "secret",
}


def load_security_config_from_env(
    *,
    env_name: str = "ENTERPIPE_SECURITY",
    file_env_name: str = "ENTERPIPE_SECURITY_FILE",
) -> SecurityConfig | None:
    raw_config = os.getenv(env_name, "").strip()
    if raw_config:
        return _parse_security_config(raw_config, source=env_name)

    raw_path = os.getenv(file_env_name, "").strip()
    if raw_path:
        return load_security_config_from_file(raw_path)
    return None


def load_security_config_from_file(path: str | Path) -> SecurityConfig:
    file_path = Path(path)
    try:
        raw_config = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SecurityConfigurationError(
            "Security configuration file cannot be read",
            details={"path": str(file_path)},
        ) from exc
    return _parse_security_config(raw_config, source=str(file_path))


def configure_security(
    registry: SecurityRegistry,
    config: SecurityConfig,
    *,
    include_entry_points: bool = True,
    store_factories: Mapping[str, ConsumerStoreFactory] | None = None,
    auth_provider_factories: Mapping[str, AuthProviderFactory] | None = None,
    rate_limiter_factories: Mapping[str, RateLimiterFactory] | None = None,
) -> SecurityRegistry:
    """Register configured security components in dependency order.

    Existing manually registered components are retained. Auth-provider factories may
    optionally accept the configured consumer-store registry as a third argument.
    """

    _reject_inline_secrets(config)
    store_factory_map = _build_factory_map(
        "consumer store",
        _PROTECTED_STORE_FACTORIES,
        store_factories,
        discover_consumer_store_plugins() if include_entry_points else None,
    )
    auth_factory_map = _build_factory_map(
        "auth provider",
        _PROTECTED_AUTH_FACTORIES,
        auth_provider_factories,
        discover_auth_provider_plugins() if include_entry_points else None,
    )
    limiter_factory_map = _build_factory_map(
        "rate limiter",
        _PROTECTED_LIMITER_FACTORIES,
        rate_limiter_factories,
        discover_rate_limiter_plugins() if include_entry_points else None,
    )

    for name, component_config in _component_section(config, "stores").items():
        registry.stores.register(
            _create_component(
                name, component_config, store_factory_map, "consumer store", ConsumerStore
            )
        )
    for name, component_config in _component_section(config, "auth_providers").items():
        registry.auth.register(
            _create_component(
                name,
                component_config,
                auth_factory_map,
                "auth provider",
                AuthProvider,
                dependency=registry.stores,
            )
        )
    for name, component_config in _component_section(config, "rate_limiters").items():
        registry.limiters.register(
            _create_component(
                name, component_config, limiter_factory_map, "rate limiter", RateLimiter
            )
        )
    return registry


def _parse_security_config(raw_config: str, *, source: str) -> SecurityConfig:
    try:
        parsed = json.loads(raw_config)
    except json.JSONDecodeError as exc:
        raise SecurityConfigurationError(
            "Security configuration must be valid JSON",
            details={"source": source},
        ) from exc
    if not isinstance(parsed, Mapping):
        raise SecurityConfigurationError(
            "Security configuration must be a JSON object",
            details={"source": source},
        )
    config = cast(SecurityConfig, parsed)
    _reject_inline_secrets(config)
    return config


def _component_section(config: SecurityConfig, section_name: str) -> Mapping[str, ComponentConfig]:
    section = config.get(section_name, {})
    if not isinstance(section, Mapping):
        raise SecurityConfigurationError(
            "Security component section must be an object",
            details={"section": section_name},
        )
    components: dict[str, ComponentConfig] = {}
    for raw_name, raw_config in section.items():
        name = str(raw_name).strip()
        if not name or not isinstance(raw_config, Mapping):
            raise SecurityConfigurationError(
                "Security component entries must be named objects",
                details={"section": section_name, "component": str(raw_name)},
            )
        components[name] = cast(ComponentConfig, raw_config)
    return components


def _build_factory_map(
    kind: str,
    protected: Mapping[str, FactoryT],
    configured: Mapping[str, FactoryT] | None,
    discovered: Mapping[str, FactoryT] | None,
) -> dict[str, FactoryT]:
    result = {_factory_name(name): factory for name, factory in protected.items()}
    protected_names = frozenset(result)
    for source_name, factories in (("configured", configured), ("entry-point", discovered)):
        if factories is None:
            continue
        for raw_name, factory in factories.items():
            name = _factory_name(raw_name)
            if name in protected_names:
                raise SecurityConfigurationError(
                    f"Cannot override protected {kind} factory",
                    details={"type": name, "source": source_name},
                )
            if name in result:
                raise SecurityConfigurationError(
                    f"Duplicate {kind} factory",
                    details={"type": name, "source": source_name},
                )
            result[name] = factory
    return result


def _factory_name(name: str) -> str:
    normalized = name.strip().lower()
    if not normalized:
        raise SecurityConfigurationError("Security component factory name cannot be empty")
    return normalized


def _create_component(
    name: str,
    config: ComponentConfig,
    factories: Mapping[str, Any],
    kind: str,
    expected_type: type[Any],
    *,
    dependency: Any | None = None,
) -> Any:
    component_type = str(config.get("type", "")).strip().lower()
    if not component_type:
        raise SecurityConfigurationError(
            f"{kind.title()} type is required",
            details={"component": name},
        )
    factory = factories.get(component_type)
    if factory is None:
        raise SecurityConfigurationError(
            f"Unknown {kind} type",
            details={"component": name, "type": component_type},
        )
    component = _call_factory(factory, name, config, dependency)
    if not isinstance(component, expected_type):
        raise SecurityConfigurationError(
            f"{kind.title()} factory returned an invalid component",
            details={"component": name, "type": component_type},
        )
    return component


def _call_factory(
    factory: Any,
    name: str,
    config: ComponentConfig,
    dependency: Any | None,
) -> Any:
    if dependency is None:
        return factory(name, config)
    try:
        signature = inspect.signature(factory)
    except (TypeError, ValueError):
        return factory(name, config)
    try:
        signature.bind(name, config, dependency)
    except TypeError:
        return factory(name, config)
    return factory(name, config, dependency)


def _reject_inline_secrets(value: Any, *, path: tuple[str, ...] = ()) -> None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key).strip().lower()
            child_path = (*path, str(raw_key))
            if key in _INLINE_SECRET_FIELDS and not key.endswith("_env"):
                raise SecurityConfigurationError(
                    "Inline secrets are not allowed in security configuration; use an *_env field",
                    details={"field": ".".join(child_path)},
                )
            _reject_inline_secrets(child, path=child_path)
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_inline_secrets(child, path=(*path, str(index)))
