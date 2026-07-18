from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceError
from enterpipelite.resources.base import ResourceOperation, ResourceProvider


class ExampleProvider(ResourceProvider):
    async def connect(self) -> None:
        # Create your client or pool here. Keep optional imports inside this method.
        return None

    async def close(self) -> None:
        # Close your client or pool here.
        await super().close()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        try:
            return {"action": operation.action, "params": dict(params)}
        except Exception as exc:
            raise ResourceError("Example provider operation failed") from exc


def create_provider(name: str, config: Mapping[str, Any]) -> ExampleProvider:
    return ExampleProvider(name)


plugin = create_provider
