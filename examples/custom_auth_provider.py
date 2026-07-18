"""Template for an auth provider backed by verified upstream middleware."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import Request

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import AuthOpenAPIDefinition, AuthProvider, AuthRequirement

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


class UpstreamPrincipalProvider(AuthProvider):
    """Read a principal set by separately configured, trusted upstream middleware.

    This provider deliberately does not trust request headers or embed credentials.
    Replace the middleware integration with an application-specific verified identity source.
    """

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        del requirement
        principal = getattr(request.state, "upstream_principal", None)
        return principal if isinstance(principal, Principal) else None

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        del requirement
        return {"WWW-Authenticate": "Upstream"}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return AuthOpenAPIDefinition(
            name="UpstreamIdentity",
            scheme={"type": "http", "scheme": "bearer", "bearerFormat": "External"},
        )


security_registry.auth.register(UpstreamPrincipalProvider("upstream-identity"))


@get(
    "/me",
    category="Security",
    auth={"provider": "upstream-identity", "scopes": ["profile:read"]},
    registry=registry,
)
async def me(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject}


app = EnterPipeApp(
    title="EnterPipeLite Custom Auth Provider Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
