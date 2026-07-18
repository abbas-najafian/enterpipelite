"""OIDC resource-server configuration that defers discovery until authentication."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/reports",
    category="Security",
    auth={"provider": "company-oidc", "scopes": ["reports:read"]},
    registry=registry,
)
async def reports(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject}


app = EnterPipeApp(
    title="EnterPipeLite OIDC Resource Server Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "auth_providers": {
            "company-oidc": {
                "type": "oidc",
                "discovery_url": "https://identity.example.invalid/.well-known/openid-configuration",
                "audiences_env": "EXAMPLE_OIDC_AUDIENCES",
                "algorithms": ["RS256"],
                "consumer_claim": "client_id",
            }
        }
    },
).build()
