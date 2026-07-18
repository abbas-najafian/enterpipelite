from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from enterpipelite import EndpointResult, EnterPipeApp, get, post
from enterpipelite.core.context import RequestContext
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import SecurityRegistry


class DemoResourceProvider(ResourceProvider):
    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        if operation.action == "read":
            return {"id": params.get("id", 1), "name": "Demo"}
        return {"action": operation.action, "params": dict(params)}


registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()
resource_registry.register(DemoResourceProvider("demo_resource"))


@post(
    "/handler/products",
    body={"name": str, "price": float},
    category="Endpoint modes",
    registry=registry,
)
async def handler_mode(payload: dict[str, object]) -> EndpointResult:
    """Handler mode: the programmer writes all business logic in Python."""

    product = {
        "id": 1,
        "name": str(payload["name"]).strip().title(),
        "price": float(payload["price"]),
    }
    return EndpointResult(product, status_code=201)


@get(
    "/operation/products/{product_id}",
    category="Endpoint modes",
    registry=registry,
    operations=[
        {
            "resource": "demo_resource",
            "action": "read",
            "params": {"parameters": {"id": "product_id"}},
        }
    ],
)
async def operation_mode(product_id: int) -> None:
    """Operation mode: operation result is returned directly."""

    return None


@get(
    "/hybrid/products/{product_id}",
    category="Endpoint modes",
    registry=registry,
    operations=[
        {
            "resource": "demo_resource",
            "action": "read",
            "result_name": "product",
            "params": {"parameters": {"id": "product_id"}},
        }
    ],
)
async def hybrid_mode(product_id: int, product: dict[str, object]) -> dict[str, object]:
    """Hybrid mode: operation result is transformed by custom handler logic."""

    return {"product": product, "source": "handler", "path_id": product_id}


app = EnterPipeApp(
    title="EnterPipeLite Endpoint Modes Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
