from __future__ import annotations

import importlib
import json
import os
from collections.abc import Mapping
from typing import Any

from fastapi.encoders import jsonable_encoder

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError

from .base import ResourceOperation, ResourceProvider


class RedisProvider(ResourceProvider):
    """General Redis datasource provider for endpoint operations."""

    def __init__(
        self,
        name: str,
        *,
        url_env: str,
        key_prefix: str = "",
        encode_json: bool = True,
        decode_json: bool = True,
        client: Any | None = None,
    ) -> None:
        super().__init__(name)
        if not url_env:
            msg = "url_env is required for RedisProvider"
            raise ValueError(msg)
        self.url_env = url_env
        self.key_prefix = key_prefix
        self.encode_json = encode_json
        self.decode_json = decode_json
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
                "Install enterpipelite[redis] to use RedisProvider",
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
            close = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
            if close is not None:
                result = close()
                if hasattr(result, "__await__"):
                    await result
        self._client = None
        self.mark_disconnected()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        client = self._configured_client()
        action = operation.action.lower()
        try:
            if action == "get":
                return self._decode(await client.get(self._key(params["key"])))
            if action == "set":
                ttl = _optional_int(params, operation.params, "ttl_seconds", "ttl")
                value = self._encode(params.get("value"))
                if ttl is None:
                    await client.set(self._key(params["key"]), value)
                else:
                    await client.set(self._key(params["key"]), value, ex=ttl)
                return {"ok": True}
            if action == "delete":
                return {"deleted": await client.delete(self._key(params["key"]))}
            if action == "exists":
                return bool(await client.exists(self._key(params["key"])))
            if action == "expire":
                ttl = _required_int(params, operation.params, "ttl_seconds", "ttl")
                return bool(await client.expire(self._key(params["key"]), ttl))
            if action == "incr":
                amount = int(params.get("amount", operation.params.get("amount", 1)))
                return await client.incrby(self._key(params["key"]), amount)
            if action == "decr":
                amount = int(params.get("amount", operation.params.get("amount", 1)))
                return await client.decrby(self._key(params["key"]), amount)
            if action == "hget":
                return self._decode(
                    await client.hget(self._key(params["key"]), str(params["field"]))
                )
            if action == "hset":
                field = str(params["field"])
                return {
                    "fields_set": await client.hset(
                        self._key(params["key"]), field, self._encode(params.get("value"))
                    )
                }
            if action == "hgetall":
                return {
                    self._decode_key(field): self._decode(value)
                    for field, value in (await client.hgetall(self._key(params["key"]))).items()
                }
            if action in {"lpush", "rpush"}:
                raw_values = params.get("values", params.get("value"))
                values = raw_values if isinstance(raw_values, list) else [raw_values]
                encoded_values = [self._encode(value) for value in values]
                command = client.lpush if action == "lpush" else client.rpush
                return {"length": await command(self._key(params["key"]), *encoded_values)}
            if action == "lrange":
                start = int(params.get("start", operation.params.get("start", 0)))
                stop = int(params.get("stop", operation.params.get("stop", -1)))
                return [
                    self._decode(value)
                    for value in await client.lrange(self._key(params["key"]), start, stop)
                ]
            if action == "publish":
                return {
                    "subscribers": await client.publish(
                        str(params["channel"]), self._encode(params.get("message"))
                    )
                }
        except KeyError as exc:
            raise ResourceConfigurationError(
                "Redis operation parameter is required",
                details={"resource": self.name, "action": operation.action, "parameter": str(exc)},
            ) from exc
        except ResourceConfigurationError:
            raise
        except Exception as exc:
            raise ResourceError(
                "Redis operation failed",
                details={"resource": self.name, "action": operation.action},
            ) from exc

        raise ResourceConfigurationError(
            "Unsupported Redis operation",
            details={"resource": self.name, "action": operation.action},
        )

    def _configured_client(self) -> Any:
        if self._client is None:
            raise ResourceConfigurationError(
                "Redis client is not configured",
                details={"resource": self.name},
            )
        return self._client

    def _key(self, value: Any) -> str:
        return f"{self.key_prefix}{value}"

    def _encode(self, value: Any) -> str:
        if not self.encode_json or isinstance(value, str):
            return str(value)
        encoded = jsonable_encoder(value)
        return json.dumps(encoded, sort_keys=True, separators=(",", ":"), default=str)

    def _decode(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        if not self.decode_json:
            return value
        try:
            return json.loads(str(value))
        except json.JSONDecodeError:
            return value

    def _decode_key(self, value: Any) -> str:
        if isinstance(value, bytes):
            return value.decode("utf-8")
        return str(value)


def _optional_int(
    params: Mapping[str, Any],
    operation_params: Mapping[str, Any],
    *keys: str,
) -> int | None:
    for source in (params, operation_params):
        for key in keys:
            value = source.get(key)
            if value is not None:
                return int(value)
    return None


def _required_int(
    params: Mapping[str, Any],
    operation_params: Mapping[str, Any],
    *keys: str,
) -> int:
    value = _optional_int(params, operation_params, *keys)
    if value is None:
        raise ResourceConfigurationError("Redis operation requires ttl_seconds")
    return value


def create_provider(name: str, config: Mapping[str, Any]) -> RedisProvider:
    url_env = config.get("url_env", config.get("dsn_env"))
    if url_env is None:
        raise ResourceConfigurationError(
            "Redis datasource provider requires url_env",
            details={"resource": name},
        )
    return RedisProvider(
        name,
        url_env=str(url_env),
        key_prefix=str(config.get("key_prefix", "")),
        encode_json=bool(config.get("encode_json", True)),
        decode_json=bool(config.get("decode_json", True)),
    )


plugin = create_provider
