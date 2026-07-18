from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from enterpipelite.core.context import RequestContext


@dataclass(frozen=True)
class ResourceOperation:
    action: str
    params: Mapping[str, Any] = field(default_factory=dict)
    timeout_seconds: float | None = None


class ResourceProvider(ABC):
    """Base class for all EnterPipeLite data source plugins."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._connect_lock = asyncio.Lock()
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def ensure_connected(self) -> None:
        if self._connected:
            return
        async with self._connect_lock:
            if self._connected:
                return
            await self.connect()
            self._connected = True

    async def open(self) -> None:
        await self.ensure_connected()

    async def connect(self) -> None:
        return None

    async def disconnect(self) -> None:
        await self.close()

    async def close(self) -> None:
        self._connected = False

    def mark_disconnected(self) -> None:
        self._connected = False

    def validate_operation(self, operation: ResourceOperation) -> None:
        """Validate static operation configuration without connecting the provider."""
        return None

    @abstractmethod
    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        raise NotImplementedError
