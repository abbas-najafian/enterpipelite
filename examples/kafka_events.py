from __future__ import annotations

from typing import Any

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@post(
    "/orders",
    category="Kafka events",
    body={"order_id": int, "amount": float},
    operations=[
        {
            "resource": "events",
            "action": "send",
            "result_name": "event_ack",
            "params": {
                "parameters": {
                    "topic": {"literal": "orders.created"},
                    "key": "payload.order_id",
                    "value": "payload",
                }
            },
        }
    ],
    registry=registry,
)
async def create_order(event_ack: dict[str, Any]) -> dict[str, Any]:
    return {"published": event_ack}


app = EnterPipeApp(
    title="EnterPipeLite Kafka Events Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
    resources_config={
        "resources": {
            "events": {
                "type": "kafka",
                "bootstrap_servers_env": "ENTERPIPE_KAFKA_BOOTSTRAP_SERVERS",
                "client_id": "orders-api",
                "security_protocol": "SASL_SSL",
                "sasl_mechanism": "PLAIN",
                "sasl_username_env": "ENTERPIPE_KAFKA_USERNAME",
                "sasl_password_env": "ENTERPIPE_KAFKA_PASSWORD",
            }
        }
    },
).build()
