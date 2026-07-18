from __future__ import annotations

import asyncio


class SecurityComponent:
    """Concurrency-safe lazy lifecycle shared by security integrations."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._lifecycle_lock = asyncio.Lock()
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def ensure_connected(self) -> None:
        if self._connected:
            return
        async with self._lifecycle_lock:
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
