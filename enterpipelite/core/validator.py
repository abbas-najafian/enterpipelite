from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from .exceptions import ValidationError
from .registry import BodyField, EndpointDefinition


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump()
    return value


def validate_endpoint_input(endpoint: EndpointDefinition, values: Mapping[str, Any]) -> None:
    errors: dict[str, list[str]] = {}
    flat: dict[str, Any] = {}

    for key, value in values.items():
        value = _plain(value)
        flat[key] = value
        if isinstance(value, Mapping):
            for child_key, child_value in value.items():
                flat[str(child_key)] = child_value

    for field in endpoint.body_schema:
        _validate_body_field(field, flat.get(field.name), errors)

    for field_name, rules in endpoint.validation.items():
        _validate_rules(field_name, flat.get(field_name), rules, errors)

    if errors:
        raise ValidationError("Input validation failed", details={"fields": errors})


def _validate_body_field(field: BodyField, value: Any, errors: dict[str, list[str]]) -> None:
    rules: dict[str, Any] = {
        "required": field.required,
        "type": field.field_type,
        "min": field.min,
        "max": field.max,
        "min_length": field.min_length,
        "max_length": field.max_length,
        "regex": field.regex,
        "choices": field.choices,
    }
    _validate_rules(field.name, value, rules, errors)


def _validate_rules(
    field_name: str,
    value: Any,
    rules: Mapping[str, Any],
    errors: dict[str, list[str]],
) -> None:
    field_errors: list[str] = []
    required = bool(rules.get("required", False))
    if value is None:
        if required:
            field_errors.append("is required")
        if field_errors:
            errors[field_name] = field_errors
        return

    expected_type = rules.get("type")
    if isinstance(expected_type, str):
        expected_type = {"str": str, "int": int, "float": float, "bool": bool}.get(
            expected_type.lower()
        )
    if isinstance(expected_type, type) and not isinstance(value, expected_type):
        field_errors.append(f"must be {expected_type.__name__}")

    minimum = rules.get("min")
    maximum = rules.get("max")
    try:
        if minimum is not None and value < minimum:
            field_errors.append(f"must be greater than or equal to {minimum}")
        if maximum is not None and value > maximum:
            field_errors.append(f"must be less than or equal to {maximum}")
    except TypeError:
        field_errors.append("cannot be compared with configured range")

    min_length = rules.get("min_length")
    max_length = rules.get("max_length")
    try:
        if min_length is not None and len(value) < min_length:
            field_errors.append(f"length must be at least {min_length}")
        if max_length is not None and len(value) > max_length:
            field_errors.append(f"length must be at most {max_length}")
    except TypeError:
        field_errors.append("does not have a length")

    pattern = rules.get("regex") or rules.get("pattern")
    if pattern is not None and not re.match(str(pattern), str(value)):
        field_errors.append("does not match required pattern")

    choices = rules.get("choices")
    if choices is not None and value not in choices:
        field_errors.append(f"must be one of {list(choices)}")

    if field_errors:
        errors[field_name] = field_errors
