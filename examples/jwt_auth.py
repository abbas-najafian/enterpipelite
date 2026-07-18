"""JWT resource-server configuration with verification material supplied at runtime."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/profile",
    category="Security",
    auth={"provider": "access-tokens", "scopes": ["profile:read"]},
    registry=registry,
)
async def profile(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject}


app = EnterPipeApp(
    title="EnterPipeLite JWT Authentication Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "auth_providers": {
            "access-tokens": {
                "type": "jwt",
                "algorithms": ["RS256"],
                "verification_key_env": "EXAMPLE_JWT_VERIFICATION_KEY",
                "issuer_env": "EXAMPLE_JWT_ISSUER",
                "audiences_env": "EXAMPLE_JWT_AUDIENCES",
                "consumer_claim": "client_id",
            }
        }
    },
).build()
