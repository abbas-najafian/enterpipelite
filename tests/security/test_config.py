from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from enterpipelite.security import (
    ApiKeyAuthProvider,
    EnvironmentConsumerStore,
    SecurityRegistry,
    configure_security,
)
from enterpipelite.security.auth.base import AuthProvider


def test_builtin_environment_and_api_key_factories_are_wired() -> None:
    registry = configure_security(
        SecurityRegistry(),
        {
            "stores": {
                "partners": {
                    "type": "environment",
                    "consumers_env": "PARTNER_CONSUMERS",
                }
            },
            "auth_providers": {
                "partner-keys": {
                    "type": "api_key",
                    "store": "partners",
                    "pepper_env": "PARTNER_API_KEY_PEPPER",
                }
            },
        },
        include_entry_points=False,
    )

    store = registry.stores.get("partners")
    provider = registry.auth.get("partner-keys")
    assert isinstance(store, EnvironmentConsumerStore)
    assert isinstance(provider, ApiKeyAuthProvider)
    assert provider.store is store


def test_external_two_argument_auth_factory_remains_compatible() -> None:
    called: list[tuple[str, Mapping[str, Any]]] = []

    class ExternalProvider(AuthProvider):
        async def authenticate(self, request, requirement):  # type: ignore[no-untyped-def]
            return None

    def factory(name: str, config: Mapping[str, Any]) -> AuthProvider:
        called.append((name, config))
        return ExternalProvider(name)

    registry = configure_security(
        SecurityRegistry(),
        {"auth_providers": {"external": {"type": "external"}}},
        include_entry_points=False,
        auth_provider_factories={"external": factory},
    )

    assert registry.auth.contains("external")
    assert called[0][0] == "external"


def test_multiple_same_type_and_mixed_auth_providers_are_named_instances() -> None:
    called: list[tuple[str, Mapping[str, Any]]] = []

    class ExternalProvider(AuthProvider):
        async def authenticate(self, request, requirement):  # type: ignore[no-untyped-def]
            return None

    class OtherProvider(AuthProvider):
        async def authenticate(self, request, requirement):  # type: ignore[no-untyped-def]
            return None

    def external_factory(name: str, config: Mapping[str, Any]) -> AuthProvider:
        called.append((name, config))
        return ExternalProvider(name)

    def other_factory(name: str, config: Mapping[str, Any]) -> AuthProvider:
        return OtherProvider(name)

    registry = configure_security(
        SecurityRegistry(),
        {
            "auth_providers": {
                "partner-auth": {"type": "external", "tenant": "partner"},
                "staff-auth": {"type": "external", "tenant": "staff"},
                "service-auth": {"type": "other"},
            }
        },
        include_entry_points=False,
        auth_provider_factories={"external": external_factory, "other": other_factory},
    )

    partner = registry.auth.get("partner-auth")
    staff = registry.auth.get("staff-auth")
    service = registry.auth.get("service-auth")
    assert isinstance(partner, ExternalProvider)
    assert isinstance(staff, ExternalProvider)
    assert isinstance(service, OtherProvider)
    assert partner is not staff
    assert [name for name, _ in called] == ["partner-auth", "staff-auth"]
    assert [provider.name for provider in registry.auth.all()] == [
        "partner-auth",
        "staff-auth",
        "service-auth",
    ]

    with pytest.raises(ValueError, match="already registered"):
        registry.auth.register(ExternalProvider("partner-auth"))
