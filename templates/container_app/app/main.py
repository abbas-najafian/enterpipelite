from __future__ import annotations

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get("/hello", registry=registry)
async def hello(name: str = "container") -> dict[str, str]:
    return {"message": f"Hello {name}"}


app = EnterPipeApp(
    title="EnterPipeLite Container Reference",
    health=True,
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
).build()
