from __future__ import annotations

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@post(
    "/orders/forward",
    body={
        "customer_id": {"type": "int", "min": 1},
        "amount": {"type": "float", "min": 0},
    },
    summary="Transform an incoming POST payload before forwarding it",
    registry=registry,
)
async def forward_order(payload: dict[str, object]) -> dict[str, object]:
    outbound_payload = {
        "customerId": payload["customer_id"],
        "totalAmount": payload["amount"],
    }
    return {"would_send": outbound_payload}


app = EnterPipeApp(
    title="Outbound POST Transform Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
