from __future__ import annotations

import pytest
from enterpipelite.resources import ResourceOperation

from example_provider.provider import ExampleProvider, create_provider


def test_factory_preserves_configured_name() -> None:
    provider = create_provider("external-resource", {})

    assert isinstance(provider, ExampleProvider)
    assert provider.name == "external-resource"


@pytest.mark.asyncio
async def test_provider_executes_operation() -> None:
    provider = ExampleProvider("external-resource")
    operation = ResourceOperation(action="lookup")

    result = await provider.execute(operation, {"item_id": 7})

    assert result == {"action": "lookup", "params": {"item_id": 7}}
    assert provider.is_connected
    await provider.close()
