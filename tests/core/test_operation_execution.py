from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from fastapi.testclient import TestClient

from enterpipelite import EnterPipeApp, get, post
from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.registry import ResourceRegistry


class FakeProvider(ResourceProvider):
    def __init__(self, name: str, result: Any = None, *, fail: bool = False) -> None:
        super().__init__(name)
        self.result = result if result is not None else {"ok": True}
        self.fail = fail
        self.calls: list[tuple[ResourceOperation, Mapping[str, Any]]] = []

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        self.calls.append((operation, params))
        if self.fail:
            raise RuntimeError("boom")
        return self.result


def test_operation_result_is_injected_into_handler() -> None:
    resource_registry = ResourceRegistry()
    provider = FakeProvider("main_db", {"id": 1, "name": "Book"})
    resource_registry.register(provider)

    @post(
        "/products",
        body={"name": str},
        operations=[
            {
                "resource": "main_db",
                "action": "insert",
                "result_name": "product",
                "params": {"parameters": {"name": "payload.name"}},
            }
        ],
    )
    async def create_product(product: dict[str, Any]) -> dict[str, Any]:
        return {"created": product}

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).post("/products", json={"name": "Book"})

    assert response.status_code == 200
    assert response.json()["data"] == {"created": {"id": 1, "name": "Book"}}
    assert provider.calls[0][1] == {"name": "Book"}


def test_nested_operation_parameter_mapping_accepts_any_mapping() -> None:
    resource_registry = ResourceRegistry()
    provider = FakeProvider("main_db", {"id": 1})
    resource_registry.register(provider)

    @get(
        "/mapped/{product_id}",
        operations=[
            {
                "resource": "main_db",
                "action": "select",
                "params": {"parameters": MappingProxyType({"id": "product_id"})},
            }
        ],
    )
    async def mapped(product_id: int) -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/mapped/7")

    assert response.status_code == 200
    assert provider.calls[0][1] == {"id": 7}


def test_operation_result_is_returned_directly_when_handler_does_not_accept_it() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("main_db", {"id": 1}))

    @get(
        "/products/{product_id}",
        operations=[
            {
                "resource": "main_db",
                "action": "select",
                "params": {"parameters": {"product_id": "product_id"}},
            }
        ],
    )
    async def get_product(product_id: int) -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/products/1")

    assert response.status_code == 200
    assert response.json()["data"] == {"id": 1}


def test_multiple_direct_operation_results_are_returned_as_mapping() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("one", {"one": True}))
    resource_registry.register(FakeProvider("two", {"two": True}))

    @get(
        "/combined",
        operations=[
            {"resource": "one", "action": "select", "result_name": "first"},
            {"resource": "two", "action": "select", "result_name": "second"},
        ],
    )
    async def combined() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/combined")

    assert response.status_code == 200
    assert response.json()["data"] == {"first": {"one": True}, "second": {"two": True}}


def test_pass_full_body_sends_body_to_provider() -> None:
    resource_registry = ResourceRegistry()
    provider = FakeProvider("main_db", {"ok": True})
    resource_registry.register(provider)

    @post(
        "/body",
        body={"name": str},
        operations=[{"resource": "main_db", "action": "function", "pass_full_body": True}],
    )
    async def full_body() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).post("/body", json={"name": "Book"})

    assert response.status_code == 200
    assert provider.calls[0][1] == {"body": {"name": "Book"}}


def test_before_callback_transforms_params_before_provider_call() -> None:
    resource_registry = ResourceRegistry()
    provider = FakeProvider("events", {"accepted": True})
    resource_registry.register(provider)

    def before(params: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {"event": {"order_id": params["order_id"], "source": "before"}}

    @post(
        "/orders",
        body={"order_id": int},
        operations=[
            {
                "resource": "events",
                "action": "send",
                "params": {"parameters": {"order_id": "payload.order_id"}},
                "before": before,
            }
        ],
    )
    async def create_order() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).post("/orders", json={"order_id": 7})

    assert response.status_code == 200
    assert provider.calls[0][1] == {"event": {"order_id": 7, "source": "before"}}


def test_after_callback_transforms_result_before_handler_injection() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("events", {"offset": 10, "partition": 2}))

    def after(result: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {"stored": True, "offset": result["offset"]}

    @post(
        "/events",
        operations=[
            {
                "resource": "events",
                "action": "send",
                "result_name": "event",
                "after": after,
            }
        ],
    )
    async def create_event(event: dict[str, Any]) -> dict[str, Any]:
        return event

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).post("/events")

    assert response.status_code == 200
    assert response.json()["data"] == {"stored": True, "offset": 10}


def test_async_operation_callbacks_are_supported() -> None:
    resource_registry = ResourceRegistry()
    provider = FakeProvider("events", {"raw": True})
    resource_registry.register(provider)

    async def before(params: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {"value": params["value"].upper()}

    async def after(result: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {"normalized": result["raw"]}

    @post(
        "/async-callbacks",
        body={"value": str},
        operations=[
            {
                "resource": "events",
                "action": "send",
                "result_name": "event",
                "params": {"parameters": {"value": "payload.value"}},
                "before": before,
                "after": after,
            }
        ],
    )
    async def async_callbacks(event: dict[str, Any]) -> dict[str, Any]:
        return event

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).post("/async-callbacks", json={"value": "demo"})

    assert response.status_code == 200
    assert provider.calls[0][1] == {"value": "DEMO"}
    assert response.json()["data"] == {"normalized": True}


def test_after_callback_result_is_available_to_later_operations() -> None:
    resource_registry = ResourceRegistry()
    first = FakeProvider("first", {"id": 5})
    second = FakeProvider("second", {"ok": True})
    resource_registry.register(first)
    resource_registry.register(second)

    def after(result: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {"normalized_id": result["id"] * 2}

    @get(
        "/chain",
        operations=[
            {"resource": "first", "action": "read", "result_name": "first_result", "after": after},
            {
                "resource": "second",
                "action": "write",
                "result_name": "second_result",
                "params": {"parameters": {"value": "first_result.normalized_id"}},
            },
        ],
    )
    async def chain(second_result: dict[str, Any]) -> dict[str, Any]:
        return second_result

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/chain")

    assert response.status_code == 200
    assert second.calls[0][1] == {"value": 10}


def test_callback_exception_is_resource_error_envelope() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("events", {"ok": True}))

    def before(params: dict[str, Any], **_: Any) -> dict[str, Any]:
        raise RuntimeError("bad callback")

    @get(
        "/callback-fail",
        operations=[{"resource": "events", "action": "send", "before": before}],
    )
    async def callback_fail() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/callback-fail")

    assert response.status_code == ResourceError.status_code
    assert response.json()["error"]["details"]["phase"] == "before"


def test_enterpipe_error_from_callback_passes_through() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("events", {"ok": True}))

    def before(params: dict[str, Any], **_: Any) -> dict[str, Any]:
        raise ResourceConfigurationError("bad callback config", details={"reason": "demo"})

    @get(
        "/callback-config-fail",
        operations=[{"resource": "events", "action": "send", "before": before}],
    )
    async def callback_config_fail() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/callback-config-fail")

    assert response.status_code == ResourceConfigurationError.status_code
    assert response.json()["error"]["code"] == "resource_configuration_error"
    assert response.json()["error"]["details"] == {"reason": "demo"}


def test_missing_resource_returns_configuration_error_envelope() -> None:
    @get("/missing", operations=[{"resource": "missing", "action": "select"}])
    async def missing() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=ResourceRegistry(), validate_resources=False).build()
    ).get("/missing")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "resource_configuration_error"


def test_provider_exception_is_resource_error_envelope() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeProvider("main_db", fail=True))

    @get("/fail", operations=[{"resource": "main_db", "action": "select"}])
    async def fail() -> None:
        return None

    response = TestClient(
        EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()
    ).get("/fail")

    assert response.status_code == ResourceError.status_code
    assert response.json()["error"]["code"] == "resource_error"
