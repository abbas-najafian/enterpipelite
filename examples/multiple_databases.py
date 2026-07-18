from __future__ import annotations

from typing import Any

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()

RESOURCE_CONFIG = {
    "resources": {
        "orders_db": {"type": "postgres", "dsn_env": "ORDERS_POSTGRES_DSN"},
        "catalog_db": {"type": "mysql", "dsn_env": "CATALOG_MYSQL_DSN"},
    }
}


@get(
    "/order-summary/{order_id}",
    category="Orders",
    operations=[
        {
            "resource": "orders_db",
            "action": "select",
            "result_name": "order",
            "params": {
                "statement": "SELECT id, product_id, total FROM orders WHERE id = :order_id",
                "parameters": {"order_id": "order_id"},
                "fetch": "one",
            },
        },
        {
            "resource": "catalog_db",
            "action": "select",
            "result_name": "product",
            "params": {
                "statement": "SELECT id, name FROM products WHERE id = :product_id",
                "parameters": {"product_id": "order.product_id"},
                "fetch": "one",
            },
        },
    ],
    registry=registry,
)
async def order_summary(order: dict[str, Any], product: dict[str, Any]) -> dict[str, Any]:
    return {"order": order, "product": product}


app = EnterPipeApp(
    title="EnterPipeLite Multiple Databases Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    resources_config=RESOURCE_CONFIG,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
).build()
