from __future__ import annotations

from typing import Any

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.context import RequestContext
from enterpipelite.core.registry import EndpointRegistry, OperationDefinition
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


def build_order_event(
    params: dict[str, Any],
    *,
    values: dict[str, Any],
    context: RequestContext,
    operation: OperationDefinition,
) -> dict[str, Any]:
    payload = params["payload"]
    return {
        "topic": "orders.created",
        "key": payload["order_id"],
        "value": {
            "event_type": "orders.created",
            "order": payload,
            "source": "enterpipelite",
        },
    }


def normalize_kafka_ack(
    result: dict[str, Any],
    *,
    params: dict[str, Any],
    values: dict[str, Any],
    context: RequestContext,
    operation: OperationDefinition,
) -> dict[str, Any]:
    return {
        "topic": result.get("topic"),
        "partition": result.get("partition"),
        "offset": result.get("offset"),
    }


@post(
    "/orders/pipeline",
    category="Pipeline callbacks",
    body={"order_id": int, "amount": float},
    operations=[
        {
            "resource": "events",
            "action": "send",
            "result_name": "event_ack",
            "params": {"parameters": {"payload": "payload"}},
            "before": build_order_event,
            "after": normalize_kafka_ack,
        }
    ],
    registry=registry,
)
async def create_order_with_pipeline(event_ack: dict[str, Any]) -> dict[str, Any]:
    return {"event": event_ack}


app = EnterPipeApp(
    title="EnterPipeLite Pipeline Callback Example",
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
            }
        }
    },
).build()
