from __future__ import annotations

import threading
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from pydantic import BaseModel

from enterpipelite import EndpointResult, EnterPipeApp, get, post


class ItemPayload(BaseModel):
    name: str
    quantity: int


def test_success_response_envelope_contains_execution_time() -> None:
    @get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    response = TestClient(EnterPipeApp().build()).get("/ping")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["status_code"] == 200
    assert body["data"] == {"ok": True}
    assert body["error"] is None
    assert isinstance(body["meta"]["execution_time_ms"], float)
    assert body["meta"]["cache_hit"] is False


def test_handler_only_endpoint_runs_custom_body_logic() -> None:
    @post("/calculate", body={"price": float, "quantity": int})
    async def calculate(payload: dict[str, object]) -> dict[str, float]:
        return {"total": float(payload["price"]) * int(payload["quantity"])}

    response = TestClient(EnterPipeApp().build()).post(
        "/calculate", json={"price": 12.5, "quantity": 3}
    )

    assert response.status_code == 200
    assert response.json()["data"] == {"total": 37.5}


def test_handler_only_endpoint_result_sets_status_code() -> None:
    @post("/created", body={"name": str})
    async def created(payload: dict[str, object]) -> EndpointResult:
        return EndpointResult({"id": 1, "name": payload["name"]}, status_code=201)

    response = TestClient(EnterPipeApp().build()).post("/created", json={"name": "Book"})

    assert response.status_code == 201
    assert response.json()["status_code"] == 201
    assert response.json()["data"] == {"id": 1, "name": "Book"}


async def model_payload_handler(payload: ItemPayload) -> dict[str, object]:
    assert isinstance(payload, ItemPayload)
    return {"name": payload.name, "quantity": payload.quantity}


def test_signature_declared_pydantic_model_reaches_handler_intact() -> None:
    post("/model")(model_payload_handler)

    response = TestClient(EnterPipeApp().build()).post(
        "/model", json={"name": "Book", "quantity": 2}
    )

    assert response.status_code == 200
    assert response.json()["data"] == {"name": "Book", "quantity": 2}


def test_response_payloads_are_json_encoded() -> None:
    timestamp = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)

    @get("/jsonable")
    async def jsonable() -> dict[str, object]:
        return {"timestamp": timestamp, "values": {1, 2}}

    response = TestClient(EnterPipeApp().build()).get("/jsonable")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "timestamp": "2026-01-02T03:04:00Z",
        "values": [1, 2],
    }


def test_sync_handler_runs_in_worker_thread() -> None:
    handler_thread: int | None = None

    @get("/sync")
    def sync_handler() -> dict[str, bool]:
        nonlocal handler_thread
        handler_thread = threading.get_ident()
        return {"ok": True}

    caller_thread = threading.get_ident()
    response = TestClient(EnterPipeApp().build()).get("/sync")

    assert response.status_code == 200
    assert response.json()["data"] == {"ok": True}
    assert handler_thread is not None
    assert handler_thread != caller_thread
