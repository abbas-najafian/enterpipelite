"""Per-consumer in-memory rate limiting for environment-backed API-key clients."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/exports",
    category="Security",
    auth={"provider": "export-api-keys", "scopes": ["exports:read"]},
    rate_limit={
        "requests": 10,
        "window_seconds": 60,
        "limiter": "consumer-limits",
        "partition_by": "consumer",
        "bucket": "exports",
    },
    registry=registry,
)
async def exports(principal: Principal) -> dict[str, str | None]:
    return {"consumer_id": principal.consumer_id}


app = EnterPipeApp(
    title="EnterPipeLite Rate-Limited Consumers Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "stores": {
            "export-consumers": {
                "type": "environment",
                "consumers_env": "EXAMPLE_EXPORT_CONSUMERS",
            }
        },
        "auth_providers": {
            "export-api-keys": {
                "type": "api_key",
                "store": "export-consumers",
                "pepper_env": "EXAMPLE_EXPORT_API_KEY_PEPPER",
            }
        },
        "rate_limiters": {"consumer-limits": {"type": "in_memory"}},
    },
).build()
