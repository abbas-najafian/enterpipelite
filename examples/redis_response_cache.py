from __future__ import annotations

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

calls = 0
registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/products/{product_id}",
    category="Caching",
    cache={"provider": "response_cache", "ttl": 30, "key_fields": ["product_id"]},
    registry=registry,
)
async def cached_product(product_id: int) -> dict[str, int]:
    global calls
    calls += 1
    return {"id": product_id, "calls": calls}


app = EnterPipeApp(
    title="EnterPipeLite Redis Response Cache Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
    resources_config={
        "resources": {
            "response_cache": {
                "type": "redis_cache",
                "url_env": "ENTERPIPE_REDIS_URL",
                "ttl_seconds": 60,
            }
        }
    },
).build()
