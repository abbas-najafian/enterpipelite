from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from enterpipelite.core.context import RequestContext
from enterpipelite.resources.base import ResourceOperation, ResourceProvider


class CustomProvider(ResourceProvider):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.connect_calls = 0
        self.close_calls = 0

    async def connect(self) -> None:
        self.connect_calls += 1

    async def close(self) -> None:
        self.close_calls += 1
        await super().close()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        return {"action": operation.action, "params": dict(params)}


@pytest.mark.asyncio
async def test_custom_provider_contract() -> None:
    provider = CustomProvider("custom")

    operation = ResourceOperation(action="read")
    provider.validate_operation(operation)
    result = await provider.execute(operation, {"id": 1})
    await provider.ensure_connected()
    await provider.close()

    assert result == {"action": "read", "params": {"id": 1}}
    assert provider.connect_calls == 1
    assert provider.close_calls == 1
    assert provider.is_connected is False


@pytest.mark.asyncio
async def test_provider_open_and_disconnect_aliases() -> None:
    provider = CustomProvider("custom")

    await provider.open()
    await provider.disconnect()

    assert provider.connect_calls == 1
    assert provider.close_calls == 1
    assert provider.is_connected is False
