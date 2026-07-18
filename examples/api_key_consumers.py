"""Environment-backed API-key consumers without embedding credentials in source."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/consumer",
    category="Security",
    auth={"provider": "partner-api-keys", "scopes": ["profile:read"]},
    registry=registry,
)
async def current_consumer(principal: Principal) -> dict[str, str | None]:
    return {"consumer_id": principal.consumer_id, "credential_id": principal.credential_id}


app = EnterPipeApp(
    title="EnterPipeLite API-Key Consumers Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "stores": {
            "partner-consumers": {
                "type": "environment",
                "consumers_env": "EXAMPLE_PARTNER_CONSUMERS",
            }
        },
        "auth_providers": {
            "partner-api-keys": {
                "type": "api_key",
                "store": "partner-consumers",
                "pepper_env": "EXAMPLE_PARTNER_API_KEY_PEPPER",
                "header": "X-Partner-API-Key",
            }
        },
    },
).build()
