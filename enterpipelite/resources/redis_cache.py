from __future__ import annotations

import importlib
import json
import os
from collections.abc import AsyncIterator, Mapping
from typing import Any

from fastapi.encoders import jsonable_encoder

from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError

from .cache import CacheProvider, _optional_int

_DEFAULT_KEY_PREFIX = "enterpipelite:cache:"


class RedisCacheProvider(CacheProvider):
    """Redis-backed cache provider for JSON-serializable response cache values."""

    def __init__(
        self,
        name: str,
        *,
        url_env: str,
        default_ttl_seconds: int | None = None,
        key_prefix: str = _DEFAULT_KEY_PREFIX,
        client: Any | None = None,
    ) -> None:
        super().__init__(name)
        if default_ttl_seconds is not None and default_ttl_seconds < 0:
            msg = "default_ttl_seconds must be greater than or equal to zero"
            raise ValueError(msg)
        if not url_env:
            msg = "url_env is required for RedisCacheProvider"
            raise ValueError(msg)
        self.url_env = url_env
        self.default_ttl_seconds = default_ttl_seconds
        self.key_prefix = key_prefix
        self._client: Any | None = client
        self._owns_client = client is None
        if client is not None:
            self._connected = True

    async def connect(self) -> None:
        if self._client is not None:
            return
        try:
            redis_asyncio = importlib.import_module("redis.asyncio")
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise ResourceConfigurationError(
                "Install enterpipelite[redis] to use RedisCacheProvider",
                details={"resource": self.name},
            ) from exc

        url = os.getenv(self.url_env, "").strip()
        if not url:
            raise ResourceConfigurationError(
                "Redis URL environment variable is not set",
                details={"resource": self.name, "env": self.url_env},
            )
        self._client = redis_asyncio.Redis.from_url(url)

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "aclose", None)
            if close is None:
                close = getattr(self._client, "close", None)
            if close is not None:
                result = close()
                if hasattr(result, "__await__"):
                    await result
        self._client = None
        self.mark_disconnected()

    async def get(self, key: str) -> Any:
        await self.ensure_connected()
        client = self._configured_client()
        try:
            raw_value = await client.get(self._redis_key(key))
        except Exception as exc:
            raise ResourceError(
                "Redis cache get failed",
                details={"resource": self.name, "key": key},
            ) from exc
        if raw_value is None:
            return None
        if isinstance(raw_value, bytes):
            raw_value = raw_value.decode("utf-8")
        try:
            return json.loads(str(raw_value))
        except json.JSONDecodeError as exc:
            raise ResourceError(
                "Redis cache value is not valid JSON",
                details={"resource": self.name, "key": key},
            ) from exc

    async def set(self, key: str, value: Any, *, ttl_seconds: int | None = None) -> None:
        await self.ensure_connected()
        client = self._configured_client()
        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        redis_key = self._redis_key(key)
        if ttl is not None and ttl <= 0:
            await self.delete(key)
            return

        try:
            encoded = jsonable_encoder(value)
            payload = json.dumps(encoded, sort_keys=True, separators=(",", ":"), default=str)
            if ttl is None:
                await client.set(redis_key, payload)
            else:
                await client.set(redis_key, payload, ex=ttl)
        except Exception as exc:
            raise ResourceError(
                "Redis cache set failed",
                details={"resource": self.name, "key": key},
            ) from exc

    async def delete(self, key: str) -> None:
        await self.ensure_connected()
        client = self._configured_client()
        try:
            await client.delete(self._redis_key(key))
        except Exception as exc:
            raise ResourceError(
                "Redis cache delete failed",
                details={"resource": self.name, "key": key},
            ) from exc

    async def clear(self) -> None:
        await self.ensure_connected()
        client = self._configured_client()
        keys: list[str] = []
        try:
            async for key in self._scan_keys(client):
                keys.append(key)
            if keys:
                await client.delete(*keys)
        except Exception as exc:
            raise ResourceError(
                "Redis cache clear failed",
                details={"resource": self.name, "key_prefix": self.key_prefix},
            ) from exc

    def _configured_client(self) -> Any:
        if self._client is None:
            raise ResourceConfigurationError(
                "Redis cache client is not configured",
                details={"resource": self.name},
            )
        return self._client

    def _redis_key(self, key: str) -> str:
        return f"{self.key_prefix}{key}"

    async def _scan_keys(self, client: Any) -> AsyncIterator[str]:
        pattern = f"{self.key_prefix}*"
        async for key in client.scan_iter(match=pattern):
            if isinstance(key, bytes):
                yield key.decode("utf-8")
            else:
                yield str(key)


def create_provider(name: str, config: Mapping[str, Any]) -> RedisCacheProvider:
    url_env = config.get("url_env", config.get("dsn_env"))
    if url_env is None:
        raise ResourceConfigurationError(
            "Redis cache provider requires url_env",
            details={"resource": name},
        )
    return RedisCacheProvider(
        name,
        url_env=str(url_env),
        default_ttl_seconds=_optional_int(config, "default_ttl_seconds", "ttl_seconds", "ttl"),
        key_prefix=str(config.get("key_prefix", _DEFAULT_KEY_PREFIX)),
    )


plugin = create_provider
