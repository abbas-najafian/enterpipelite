from __future__ import annotations

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@post(
    "/forward-json",
    body={"payload": {"type": "dict", "description": "Arbitrary JSON object"}},
    body_arg="request_body",
    summary="Forward a complete JSON body as one argument",
    registry=registry,
)
async def forward_json(request_body: dict[str, object]) -> dict[str, object]:
    return {"forwarded_body": request_body}


app = EnterPipeApp(
    title="Full JSON Forwarding Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
