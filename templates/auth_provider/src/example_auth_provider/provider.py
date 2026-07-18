"""A minimal header-token authentication provider plugin."""

from __future__ import annotations

import hmac
import os
from collections.abc import Mapping
from typing import Any

from enterpipelite.core.exceptions import AuthenticationError, SecurityConfigurationError
from enterpipelite.security import (
    AuthOpenAPIDefinition,
    AuthProvider,
    AuthProviderCapabilities,
    AuthRequirement,
    Principal,
)
from fastapi import Request

_DEFAULT_HEADER = "X-Example-Auth"
_DEFAULT_TOKEN_ENV = "EXAMPLE_AUTH_TOKEN"


class ExampleHeaderTokenAuthProvider(AuthProvider):
    """Authenticate a token header against a token stored in the environment."""

    def __init__(
        self,
        name: str,
        *,
        token_env: str = _DEFAULT_TOKEN_ENV,
        header: str = _DEFAULT_HEADER,
        scheme_name: str | None = None,
    ) -> None:
        super().__init__(name)
        self.token_env = _required_name(token_env, "token_env")
        self.header = _required_name(header, "header")
        self.scheme_name = scheme_name.strip() if scheme_name is not None else name
        if not self.scheme_name:
            raise ValueError("scheme_name cannot be empty")

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities(supports_challenge=True, supports_openapi=True)

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        del requirement
        supplied_token = request.headers.get(self.header)
        if supplied_token is None:
            return None

        expected_token = os.getenv(self.token_env)
        if not expected_token:
            raise SecurityConfigurationError(
                "Example auth provider token environment variable is not set",
                details={"env": self.token_env},
            )
        if not hmac.compare_digest(supplied_token, expected_token):
            raise AuthenticationError(
                "Authentication credentials are missing or invalid",
                headers=self.challenge_headers(AuthRequirement(provider=self.name)),
            )

        return Principal(
            subject="example-header-token",
            provider=self.name,
            cache_partition=f"principal:{self.name}:example-header-token",
        )

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        del requirement
        return {"WWW-Authenticate": f'ApiKey header="{self.header}"'}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return AuthOpenAPIDefinition(
            name=self.scheme_name,
            scheme={"type": "apiKey", "in": "header", "name": self.header},
        )


def create_provider(
    name: str,
    config: Mapping[str, Any],
    stores: Any | None = None,
) -> ExampleHeaderTokenAuthProvider:
    """Create this provider from an ``auth_providers`` configuration entry."""
    del stores
    return ExampleHeaderTokenAuthProvider(
        name,
        token_env=_config_text(config, "token_env", default=_DEFAULT_TOKEN_ENV),
        header=_config_text(config, "header", default=_DEFAULT_HEADER),
        scheme_name=_optional_config_text(config, "scheme_name", "openapi_name"),
    )


def _config_text(config: Mapping[str, Any], key: str, *, default: str) -> str:
    value = config.get(key, default)
    if not isinstance(value, str):
        raise SecurityConfigurationError(f"{key} must be a string")
    return value


def _optional_config_text(config: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        if key in config:
            value = config[key]
            if value is None:
                return None
            if not isinstance(value, str):
                raise SecurityConfigurationError(f"{key} must be a string")
            return value
    return None


def _required_name(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be empty")
    return normalized


plugin = create_provider
