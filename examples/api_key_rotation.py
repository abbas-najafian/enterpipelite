"""API-key rotation with active and retiring digests from the environment."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/orders",
    category="Security",
    auth={"provider": "rotating-partner-keys", "scopes": ["orders:read"]},
    registry=registry,
)
async def list_orders(principal: Principal) -> dict[str, str | None]:
    return {"consumer_id": principal.consumer_id, "credential_id": principal.credential_id}


app = EnterPipeApp(
    title="EnterPipeLite API-Key Rotation Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "stores": {
            "rotating-consumers": {
                "type": "environment",
                "consumers_env": "EXAMPLE_ROTATING_CONSUMERS",
            }
        },
        "auth_providers": {
            "rotating-partner-keys": {
                "type": "api_key",
                "store": "rotating-consumers",
                "pepper_env": "EXAMPLE_ROTATING_API_KEY_PEPPER",
                "header": "X-Rotating-API-Key",
            }
        },
    },
).build()
