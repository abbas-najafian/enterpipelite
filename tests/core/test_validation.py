from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from enterpipelite import EnterPipeApp, post
from enterpipelite.core.exceptions import ValidationError
from enterpipelite.core.registry import BodyField, EndpointDefinition
from enterpipelite.core.validator import validate_endpoint_input


def test_runtime_validation_returns_envelope() -> None:
    @post("/items", body={"name": {"type": "str", "min_length": 3}})
    async def create_item(payload: dict[str, object]) -> dict[str, object]:
        return payload

    response = TestClient(EnterPipeApp().build()).post("/items", json={"name": "ab"})

    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "validation_error"
    assert "name" in body["error"]["details"]["fields"]


class ValidationPayload(BaseModel):
    name: str
    age: int


async def _validation_handler() -> None:
    return None


def test_validator_flattens_models_and_accepts_valid_rules() -> None:
    endpoint = EndpointDefinition(
        path="/validate",
        method="POST",
        handler=_validation_handler,
        body_schema=(
            BodyField(
                "name",
                field_type=str,
                min_length=3,
                max_length=10,
                regex=r"^[A-Z]",
                choices=("Alice", "Bob"),
            ),
        ),
        validation={"age": {"type": "int", "min": 18, "max": 120}},
    )

    validate_endpoint_input(endpoint, {"payload": ValidationPayload(name="Alice", age=30)})


def test_validator_reports_all_rule_failures() -> None:
    endpoint = EndpointDefinition(
        path="/validate",
        method="POST",
        handler=_validation_handler,
        body_schema=(BodyField("required", required=True),),
        validation={
            "kind": {"type": "int"},
            "minimum": {"min": 10},
            "maximum": {"max": 10},
            "short": {"min_length": 3},
            "long": {"max_length": 3},
            "pattern": {"pattern": r"^ok$"},
            "choice": {"choices": ("yes", "no")},
            "range_type": {"min": 1},
            "length_type": {"min_length": 1},
        },
    )

    with pytest.raises(ValidationError) as captured:
        validate_endpoint_input(
            endpoint,
            {
                "kind": "wrong",
                "minimum": 5,
                "maximum": 15,
                "short": "ab",
                "long": "abcd",
                "pattern": "bad",
                "choice": "maybe",
                "range_type": object(),
                "length_type": 1,
            },
        )

    fields = captured.value.details["fields"]
    assert fields == {
        "required": ["is required"],
        "kind": ["must be int"],
        "minimum": ["must be greater than or equal to 10"],
        "maximum": ["must be less than or equal to 10"],
        "short": ["length must be at least 3"],
        "long": ["length must be at most 3"],
        "pattern": ["does not match required pattern"],
        "choice": ["must be one of ['yes', 'no']"],
        "range_type": ["cannot be compared with configured range"],
        "length_type": ["does not have a length"],
    }


def test_request_validation_details_are_json_encoded() -> None:
    @post("/strict", body={"count": int})
    async def strict(payload: dict[str, object]) -> dict[str, object]:
        return payload

    response = TestClient(EnterPipeApp().build()).post("/strict", json={"count": "not-an-int"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
