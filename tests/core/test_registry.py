from __future__ import annotations

import pytest

from enterpipelite.core.injector import get_resource_registry
from enterpipelite.core.parameter_builder import merge_parameters
from enterpipelite.core.registry import EndpointDefinition, EndpointRegistry
from enterpipelite.resources.registry import resources


async def handler() -> dict[str, bool]:
    return {"ok": True}


def test_registry_rejects_duplicate_method_and_path() -> None:
    local = EndpointRegistry()
    local.register(EndpointDefinition(path="/x", method="GET", handler=handler))

    with pytest.raises(ValueError, match="already registered"):
        local.register(EndpointDefinition(path="/x", method="GET", handler=handler))


def test_registry_all_returns_copy() -> None:
    local = EndpointRegistry()
    local.register(EndpointDefinition(path="/x", method="GET", handler=handler))

    endpoints = local.all()

    assert isinstance(endpoints, tuple)
    assert len(endpoints) == 1


def test_compatibility_helpers_return_registry_and_merge_parameters() -> None:
    assert get_resource_registry() is resources
    assert merge_parameters({"one": 1, "shared": "first"}, {"two": 2, "shared": "second"}) == {
        "one": 1,
        "two": 2,
        "shared": "second",
    }
