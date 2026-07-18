from __future__ import annotations

from typing import Any

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()

RESOURCE_CONFIG = {
    "resources": {
        "billing_api": {
            "type": "http",
            "base_url": "https://billing.example.com",
            "api_key_env": "BILLING_API_KEY",
            "api_key_header": "X-API-Key",
        },
        "crm_api": {
            "type": "http",
            "base_url": "https://crm.example.com",
            "api_key_env": "CRM_TOKEN",
            "api_key_header": "Authorization",
            "api_key_prefix": "Bearer ",
        },
    }
}


@post(
    "/orders/forward",
    body={"order_id": int, "amount": float, "customer_id": int},
    operations=[
        {
            "resource": "billing_api",
            "action": "POST",
            "result_name": "billing_response",
            "params": {
                "path": "/orders",
                "json": {"id": "payload.order_id", "total": "payload.amount"},
            },
        },
        {
            "resource": "crm_api",
            "action": "POST",
            "result_name": "crm_response",
            "params": {
                "path": "/customers/events",
                "json": {
                    "customer_id": "payload.customer_id",
                    "event": {"literal": "order_created"},
                },
            },
        },
    ],
    registry=registry,
)
async def forward_order(
    billing_response: dict[str, Any], crm_response: dict[str, Any]
) -> dict[str, Any]:
    return {"billing": billing_response, "crm": crm_response}


app = EnterPipeApp(
    title="EnterPipeLite Multiple Web APIs Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    resources_config=RESOURCE_CONFIG,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
).build()
