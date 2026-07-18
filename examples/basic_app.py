from __future__ import annotations

from enterpipelite import EnterPipeApp, get, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get("/hello", tags=["examples"], summary="Say hello", registry=registry)
async def hello(name: str = "world") -> dict[str, str]:
    return {"message": f"Hello {name}"}


@post(
    "/items",
    tags=["examples"],
    status_code=201,
    body={
        "name": {"type": "str", "min_length": 2, "description": "Item name"},
        "price": {"type": "float", "min": 0},
    },
    registry=registry,
)
async def create_item(payload: dict[str, object]) -> dict[str, object]:
    return {"id": 1, **payload}


app = EnterPipeApp(
    title="EnterPipeLite Basic Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
