from __future__ import annotations

from pathlib import Path
from typing import Any

from enterpipelite import EnterPipeApp, delete, get, post, put
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()

# Real credentials live in .env/environment. The code only references the env var name.
STATEMENT_ROOT = Path(__file__).resolve().parent
RESOURCE_CONFIG = {
    "resources": {
        "main_db": {
            "type": "postgres",
            "dsn_env": "ENTERPIPE_POSTGRES_DSN",
            "statement_root": str(STATEMENT_ROOT),
        }
    }
}


@get(
    "/products/{product_id}",
    tags=["crud"],
    registry=registry,
    summary="Read one product with a direct database operation response",
    operations=[
        {
            "resource": "main_db",
            "action": "select",
            "result_name": "product",
            "params": {
                "statement_file": "statements.toml",
                "statement_name": "get_product",
                "parameters": {"product_id": "product_id"},
                "fetch": "one",
            },
        }
    ],
)
async def get_product(product_id: int) -> None:
    return None


@post(
    "/products",
    tags=["crud"],
    registry=registry,
    status_code=201,
    body={"name": str, "price": {"type": "float", "min": 0}},
    summary="Create one product and inject the database result into business logic",
    operations=[
        {
            "resource": "main_db",
            "action": "insert",
            "result_name": "product",
            "params": {
                "statement_file": "statements.toml",
                "statement_name": "create_product",
                "parameters": {"name": "payload.name", "price": "payload.price"},
                "fetch": "one",
            },
        }
    ],
)
async def create_product(product: dict[str, Any]) -> dict[str, Any]:
    return {"product": product, "message": "created"}


@put(
    "/products/{product_id}",
    tags=["crud"],
    registry=registry,
    body={"name": str, "price": {"type": "float", "min": 0}},
    operations=[
        {
            "resource": "main_db",
            "action": "update",
            "result_name": "product",
            "params": {
                "statement_file": "statements.toml",
                "statement_name": "update_product",
                "parameters": {
                    "product_id": "product_id",
                    "name": "payload.name",
                    "price": "payload.price",
                },
                "fetch": "one",
            },
        }
    ],
)
async def update_product(product: dict[str, Any]) -> dict[str, Any]:
    return product


@delete(
    "/products/{product_id}",
    tags=["crud"],
    registry=registry,
    operations=[
        {
            "resource": "main_db",
            "action": "delete",
            "params": {
                "statement_file": "statements.toml",
                "statement_name": "delete_product",
                "parameters": {"product_id": "product_id"},
                "fetch": "none",
            },
        }
    ],
)
async def delete_product(product_id: int) -> None:
    return None


app = EnterPipeApp(
    title="EnterPipeLite CRUD Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    resources_config=RESOURCE_CONFIG,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_resource_entry_points=False,
).build()
