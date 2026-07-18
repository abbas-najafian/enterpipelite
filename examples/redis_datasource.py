from __future__ import annotations

from typing import Any

from enterpipelite import EnterPipeApp, get, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/profiles/{user_id}",
    category="Redis datasource",
    operations=[
        {
            "resource": "redis_store",
            "action": "get",
            "result_name": "profile",
            "params": {"parameters": {"key": "user_id"}},
        }
    ],
    registry=registry,
)
async def read_profile(profile: dict[str, Any] | None) -> dict[str, Any] | None:
    return profile


@post(
    "/profiles",
    category="Redis datasource",
    body={"user_id": str, "name": str},
    operations=[
        {
            "resource": "redis_store",
            "action": "set",
            "result_name": "write_result",
            "params": {
                "parameters": {"key": "payload.user_id", "value": "payload"},
                "ttl_seconds": 3600,
            },
        }
    ],
    registry=registry,
)
async def write_profile(write_result: dict[str, Any]) -> dict[str, Any]:
    return write_result


app = EnterPipeApp(
    title="EnterPipeLite Redis Datasource Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
    resources_config={
        "resources": {
            "redis_store": {
                "type": "redis_data",
                "url_env": "ENTERPIPE_REDIS_URL",
                "key_prefix": "profiles:",
            }
        }
    },
).build()
