from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from time import monotonic
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError

from .base import ResourceOperation, ResourceProvider


@dataclass
class CacheEntry:
    value: Any
    expires_at: float | None
    created_at: float


class CacheProvider(ResourceProvider, ABC):
    @abstractmethod
    async def get(self, key: str) -> Any:
        raise NotImplementedError

    @abstractmethod
    async def set(self, key: str, value: Any, *, ttl_seconds: int | None = None) -> None:
        raise NotImplementedError

    async def delete(self, key: str) -> None:
        raise NotImplementedError

    async def clear(self) -> None:
        raise NotImplementedError

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        action = operation.action.lower()
        if action == "get":
            return await self.get(str(params["key"]))
        if action == "set":
            ttl_seconds = params.get("ttl_seconds", operation.timeout_seconds)
            ttl = None if ttl_seconds is None else int(ttl_seconds)
            await self.set(str(params["key"]), params.get("value"), ttl_seconds=ttl)
            return None
        if action == "delete":
            await self.delete(str(params["key"]))
            return None
        if action == "clear":
            await self.clear()
            return None
        raise ResourceConfigurationError(
            "Unsupported cache operation",
            details={"resource": self.name, "action": operation.action},
        )


class InMemoryCacheProvider(CacheProvider):
    """Process-local response cache provider with TTL support."""

    def __init__(
        self,
        name: str,
        *,
        default_ttl_seconds: int | None = None,
        max_entries: int = 1024,
    ) -> None:
        super().__init__(name)
        if default_ttl_seconds is not None and default_ttl_seconds < 0:
            msg = "default_ttl_seconds must be greater than or equal to zero"
            raise ValueError(msg)
        if max_entries < 1:
            msg = "max_entries must be greater than zero"
            raise ValueError(msg)
        self.default_ttl_seconds = default_ttl_seconds
        self.max_entries = max_entries
        self._entries: dict[str, CacheEntry] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any:
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._is_expired(entry):
                self._entries.pop(key, None)
                return None
            return entry.value

    async def set(self, key: str, value: Any, *, ttl_seconds: int | None = None) -> None:
        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl is not None and ttl <= 0:
            async with self._lock:
                self._entries.pop(key, None)
            return

        now = monotonic()
        expires_at = None if ttl is None else now + ttl
        async with self._lock:
            self._prune_expired(now)
            while len(self._entries) >= self.max_entries:
                oldest_key = min(self._entries, key=lambda item: self._entries[item].created_at)
                self._entries.pop(oldest_key, None)
            self._entries[key] = CacheEntry(value=value, expires_at=expires_at, created_at=now)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._entries.pop(key, None)

    async def clear(self) -> None:
        async with self._lock:
            self._entries.clear()

    async def close(self) -> None:
        await self.clear()
        await super().close()

    def _is_expired(self, entry: CacheEntry, now: float | None = None) -> bool:
        if entry.expires_at is None:
            return False
        current = monotonic() if now is None else now
        return entry.expires_at <= current

    def _prune_expired(self, now: float) -> None:
        expired = [key for key, entry in self._entries.items() if self._is_expired(entry, now)]
        for key in expired:
            self._entries.pop(key, None)


def _optional_int(config: Mapping[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in config and config[key] is not None:
            return int(config[key])
    return None


def create_provider(name: str, config: Mapping[str, Any]) -> InMemoryCacheProvider:
    return InMemoryCacheProvider(
        name,
        default_ttl_seconds=_optional_int(config, "default_ttl_seconds", "ttl_seconds", "ttl"),
        max_entries=int(config.get("max_entries", 1024)),
    )


plugin = create_provider
