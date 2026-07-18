from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping

from fastapi import Request

from enterpipelite.security.lifecycle import SecurityComponent
from enterpipelite.security.models import (
    AuthOpenAPIDefinition,
    AuthProviderCapabilities,
    AuthRequirement,
    Principal,
)


class AuthProvider(SecurityComponent, ABC):
    """Contract implemented by authentication and identity providers."""

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities()

    @abstractmethod
    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        """Return an authenticated principal or None when credentials are absent."""

        raise NotImplementedError

    async def authorize(self, principal: Principal, requirement: AuthRequirement) -> bool:
        """Apply provider-specific authorization after common scope and role checks."""

        return True

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {}

    def openapi_definition(self) -> AuthOpenAPIDefinition | None:
        return None
