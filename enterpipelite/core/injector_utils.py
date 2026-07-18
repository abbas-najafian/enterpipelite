from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .exceptions import ResourceConfigurationError


def pick_fields(values: Mapping[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: values[field] for field in fields if field in values}


def resolve_path(values: Mapping[str, Any], path: str) -> Any:
    current: Any = values
    for part in path.split("."):
        if isinstance(current, Mapping):
            if part not in current:
                raise ResourceConfigurationError(
                    "Operation parameter path cannot be resolved",
                    details={"path": path, "missing": part},
                )
            current = current[part]
        else:
            if not hasattr(current, part):
                raise ResourceConfigurationError(
                    "Operation parameter path cannot be resolved",
                    details={"path": path, "missing": part},
                )
            current = getattr(current, part)
    return current


def resolve_parameter_mapping(
    mapping: Mapping[str, Any] | None,
    values: Mapping[str, Any],
) -> dict[str, Any]:
    if not mapping:
        return dict(values)
    resolved: dict[str, Any] = {}
    for target, source in mapping.items():
        if isinstance(source, Mapping) and "literal" in source:
            resolved[target] = source["literal"]
        elif isinstance(source, str):
            resolved[target] = resolve_path(values, source)
        else:
            resolved[target] = source
    return resolved
