from __future__ import annotations

import warnings
from collections.abc import Mapping

from fastapi import Request

from enterpipelite.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceededError,
    SecurityConfigurationError,
)

from .auth.base import AuthProvider
from .models import (
    AuthRequirement,
    Principal,
    RateLimitDecision,
    RateLimitRequest,
)
from .registry import SecurityRegistry


class SecurityManager:
    """Coordinates registered security components without coupling them to the engine."""

    def __init__(self, registry: SecurityRegistry) -> None:
        self.registry = registry

    def resolve_auth_provider(self, requirement: AuthRequirement) -> AuthProvider:
        try:
            return self.registry.auth.get(requirement.provider)
        except KeyError as exc:
            raise SecurityConfigurationError(
                "Required auth provider is not registered",
                details={"provider": requirement.provider},
            ) from exc

    def resolve_auth_providers(self, requirement: AuthRequirement) -> tuple[AuthProvider, ...]:
        warnings.warn(
            "resolve_auth_providers() is deprecated; use resolve_auth_provider()",
            DeprecationWarning,
            stacklevel=2,
        )
        return (self.resolve_auth_provider(requirement),)

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        provider = self.resolve_auth_provider(requirement)
        await provider.ensure_connected()
        try:
            principal = await provider.authenticate(request, requirement)
        except AuthenticationError:
            raise AuthenticationError(
                "Authentication credentials are missing or invalid",
                headers=provider.challenge_headers(requirement),
            ) from None
        if principal is not None:
            await self.authorize(provider, principal, requirement)
            return principal
        if requirement.optional:
            return None
        raise AuthenticationError(
            "Authentication credentials are missing or invalid",
            headers=provider.challenge_headers(requirement),
        )

    async def authorize(
        self,
        provider: AuthProvider,
        principal: Principal,
        requirement: AuthRequirement,
    ) -> None:
        missing_scopes = requirement.scopes.difference(principal.scopes)
        missing_roles = requirement.roles.difference(principal.roles)
        if missing_scopes or missing_roles:
            raise AuthorizationError(
                "Principal does not satisfy the authorization requirement",
                details={
                    "missing_scopes": sorted(missing_scopes),
                    "missing_roles": sorted(missing_roles),
                },
            )
        if not await provider.authorize(principal, requirement):
            raise AuthorizationError("Authorization was denied by the auth provider")

    async def apply_rate_limit(self, request: RateLimitRequest) -> RateLimitDecision:
        limiter = self.registry.limiters.get_optional(request.policy.limiter)
        if limiter is None:
            raise SecurityConfigurationError(
                "Rate limiter is not registered",
                details={"limiter": request.policy.limiter, "policy": request.policy.name},
            )
        await limiter.ensure_connected()
        decision = await limiter.check(request)
        if decision.allowed:
            return decision
        raise RateLimitExceededError(
            "Rate limit exceeded",
            details={
                "policy": request.policy.name,
                "limit": decision.limit,
                "remaining": decision.remaining,
                "reset_at": decision.reset_at.isoformat(),
            },
            headers=self._rate_limit_headers(decision),
        )

    @staticmethod
    def _rate_limit_headers(decision: RateLimitDecision) -> Mapping[str, str]:
        headers = dict(decision.headers)
        headers.setdefault("X-RateLimit-Limit", str(decision.limit))
        headers.setdefault("X-RateLimit-Remaining", str(decision.remaining))
        headers.setdefault("X-RateLimit-Reset", decision.reset_at.isoformat())
        if decision.retry_after_seconds is not None:
            headers.setdefault("Retry-After", str(max(0, int(decision.retry_after_seconds))))
        return headers
