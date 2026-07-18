from __future__ import annotations

import importlib
import inspect
import json
import os
from collections.abc import Mapping
from datetime import datetime
from typing import Any, cast

from enterpipelite.core.exceptions import (
    AuthProviderUnavailableError,
    SecurityConfigurationError,
)
from enterpipelite.security.models import Consumer, ConsumerCredential, Credential

from .base import MutableConsumerStore

_PUT_CREDENTIAL_SCRIPT = """
local consumer_key = KEYS[1]
local credential_key = KEYS[2]
local digest_key = KEYS[3]
local credential_id = ARGV[1]
local consumer_id = ARGV[2]
local digest = ARGV[3]
local encoded = ARGV[4]
local prefix = ARGV[5]

if redis.call('EXISTS', consumer_key) == 0 then
    return 'missing_consumer'
end

local digest_owner = redis.call('GET', digest_key)
if digest_owner and digest_owner ~= credential_id then
    return 'digest_conflict'
end

local existing_raw = redis.call('GET', credential_key)
if existing_raw then
    local ok, existing = pcall(cjson.decode, existing_raw)
    if not ok or type(existing) ~= 'table' then
        return redis.error_reply('invalid existing credential record')
    end
    if existing['consumer_id'] ~= consumer_id then
        return 'credential_conflict'
    end
    if existing['kind'] ~= 'api_key' then
        return redis.error_reply('invalid existing credential kind')
    end
    local old_digest = existing['digest']
    if type(old_digest) ~= 'string' or #old_digest ~= 67
        or not string.match(old_digest, '^v1:[0-9a-f]+$') then
        return redis.error_reply('invalid existing credential digest')
    end
    if old_digest ~= digest then
        local old_digest_key = prefix .. 'digest:' .. old_digest
        if redis.call('GET', old_digest_key) == credential_id then
            redis.call('DEL', old_digest_key)
        end
    end
end

redis.call('SET', credential_key, encoded)
redis.call('SET', digest_key, credential_id)
return 'ok'
"""

_REVOKE_CREDENTIAL_SCRIPT = """
local credential_key = KEYS[1]
local credential_id = ARGV[1]
local prefix = ARGV[2]
local raw = redis.call('GET', credential_key)
if not raw then
    return 'missing'
end
local ok, credential = pcall(cjson.decode, raw)
if not ok or type(credential) ~= 'table' then
    return redis.error_reply('invalid credential record')
end
if credential['kind'] ~= 'api_key' then
    return redis.error_reply('invalid credential kind')
end
local digest = credential['digest']
if type(digest) ~= 'string' or #digest ~= 67
    or not string.match(digest, '^v1:[0-9a-f]+$') then
    return redis.error_reply('invalid credential digest')
end
credential['status'] = 'revoked'
redis.call('SET', credential_key, cjson.encode(credential))
redis.call('SET', prefix .. 'digest:' .. digest, credential_id)
return 'ok'
"""


class RedisConsumerStore(MutableConsumerStore):
    """Redis-backed named consumer store with direct credential digest indexes."""

    def __init__(
        self,
        name: str,
        *,
        url_env: str,
        key_prefix: str = "enterpipelite:security:",
        client: Any | None = None,
    ) -> None:
        super().__init__(name)
        normalized_env = url_env.strip()
        if not normalized_env:
            raise ValueError("url_env cannot be empty")
        self.url_env = normalized_env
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
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise SecurityConfigurationError(
                "Install enterpipelite[redis] to use RedisConsumerStore",
                details={"store": self.name},
            ) from exc
        url = os.getenv(self.url_env, "").strip()
        if not url:
            raise SecurityConfigurationError(
                "Redis URL environment variable is not set",
                details={"store": self.name, "env": self.url_env},
            )
        self._client = redis_asyncio.Redis.from_url(url)

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            close = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
            if close is not None:
                result = close()
                if inspect.isawaitable(result):
                    await result
        self._client = None
        self.mark_disconnected()

    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        client = await self._configured_client()
        raw = await self._call(
            client.get, self._consumer_key(consumer_id), operation="get_consumer"
        )
        if raw is None:
            return None
        return _decode_consumer(raw, store_name=self.name)

    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        if kind != "api_key":
            return None
        client = await self._configured_client()
        credential_id = await self._call(
            client.get, self._digest_key(identifier), operation="get_credential_index"
        )
        if credential_id is None:
            return None
        normalized_id = _decode_text(credential_id)
        raw_credential = await self._call(
            client.get, self._credential_key(normalized_id), operation="get_credential"
        )
        if raw_credential is None:
            return None
        credential = _decode_credential(raw_credential, store_name=self.name)
        if credential.digest != identifier:
            raise SecurityConfigurationError(
                "Redis credential digest index is inconsistent",
                details={"store": self.name},
            )
        consumer = await self.get_consumer(credential.consumer_id)
        if consumer is None:
            raise SecurityConfigurationError(
                "Redis credential references a missing consumer",
                details={"store": self.name},
            )
        return ConsumerCredential(consumer=consumer, credential=credential)

    async def upsert_consumer(self, consumer: Consumer) -> None:
        client = await self._configured_client()
        await self._call(
            client.set,
            self._consumer_key(consumer.id),
            _encode_consumer(consumer),
            operation="upsert_consumer",
        )

    async def put_credential(self, credential: Credential) -> None:
        _validate_api_key_credential(credential)
        if not credential.consumer_id:
            raise ValueError("Credential consumer_id is required")
        client = await self._configured_client()
        result = await self._atomic_script(
            client,
            _PUT_CREDENTIAL_SCRIPT,
            keys=(
                self._consumer_key(credential.consumer_id),
                self._credential_key(credential.id),
                self._digest_key(credential.digest),
            ),
            args=(
                credential.id,
                credential.consumer_id,
                credential.digest,
                _encode_credential(credential),
                self.key_prefix,
            ),
            operation="put_credential",
        )
        outcome = _decode_text(result)
        if outcome == "missing_consumer":
            raise ValueError("Credential consumer does not exist")
        if outcome == "digest_conflict":
            raise ValueError("Credential digest is already assigned")
        if outcome == "credential_conflict":
            raise ValueError("Credential id is already assigned to another consumer")
        if outcome != "ok":
            raise SecurityConfigurationError(
                "Redis credential mutation returned an invalid result",
                details={"store": self.name},
            )

    async def revoke_credential(self, credential_id: str) -> None:
        client = await self._configured_client()
        result = await self._atomic_script(
            client,
            _REVOKE_CREDENTIAL_SCRIPT,
            keys=(self._credential_key(credential_id),),
            args=(credential_id, self.key_prefix),
            operation="revoke_credential",
        )
        outcome = _decode_text(result)
        if outcome not in {"ok", "missing"}:
            raise SecurityConfigurationError(
                "Redis credential revocation returned an invalid result",
                details={"store": self.name},
            )

    async def _configured_client(self) -> Any:
        await self.ensure_connected()
        if self._client is None:  # pragma: no cover - lifecycle invariant
            raise SecurityConfigurationError(
                "Redis consumer store client is not configured",
                details={"store": self.name},
            )
        return self._client

    async def _call(self, function: Any, *args: Any, operation: str) -> Any:
        try:
            return await function(*args)
        except (SecurityConfigurationError, ValueError):
            raise
        except Exception as exc:
            raise AuthProviderUnavailableError(
                "Authentication provider storage is unavailable",
                details={"store": self.name, "operation": operation},
            ) from exc

    async def _atomic_script(
        self,
        client: Any,
        script: str,
        *,
        keys: tuple[str, ...],
        args: tuple[str, ...],
        operation: str,
    ) -> Any:
        try:
            return await client.eval(script, len(keys), *keys, *args)
        except (SecurityConfigurationError, ValueError):
            raise
        except Exception as exc:
            raise AuthProviderUnavailableError(
                "Authentication provider storage is unavailable",
                details={"store": self.name, "operation": operation},
            ) from exc

    def _consumer_key(self, consumer_id: str) -> str:
        return f"{self.key_prefix}consumer:{consumer_id}"

    def _credential_key(self, credential_id: str) -> str:
        return f"{self.key_prefix}credential:{credential_id}"

    def _digest_key(self, digest: str) -> str:
        return f"{self.key_prefix}digest:{digest}"


def create_store(name: str, config: Mapping[str, Any]) -> RedisConsumerStore:
    url_env = config.get("url_env")
    if url_env is None:
        raise SecurityConfigurationError(
            "Redis consumer store requires url_env",
            details={"store": name},
        )
    return RedisConsumerStore(
        name,
        url_env=str(url_env),
        key_prefix=str(config.get("key_prefix", "enterpipelite:security:")),
    )


def _encode_consumer(consumer: Consumer) -> str:
    return json.dumps(
        {
            "id": consumer.id,
            "display_name": consumer.display_name,
            "enabled": consumer.enabled,
            "scopes": sorted(consumer.scopes),
            "roles": sorted(consumer.roles),
            "metadata": dict(consumer.metadata),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _encode_credential(credential: Credential) -> str:
    _validate_api_key_credential(credential)
    return json.dumps(
        {
            "id": credential.id,
            "consumer_id": credential.consumer_id,
            "kind": credential.kind,
            "digest": credential.digest,
            "status": credential.status,
            "scopes": sorted(credential.scopes),
            "not_before": _encode_datetime(credential.not_before),
            "expires_at": _encode_datetime(credential.expires_at),
            "metadata": dict(credential.metadata),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _decode_consumer(raw: Any, *, store_name: str) -> Consumer:
    value = _decode_json_object(raw, store_name=store_name, record="consumer")
    _require_exact_fields(
        value,
        {"id", "display_name", "enabled", "scopes", "roles", "metadata"},
        store_name=store_name,
        record="consumer",
    )
    try:
        return Consumer(
            id=_text(value["id"]),
            display_name=_nullable_text(value["display_name"]),
            enabled=_bool(value["enabled"]),
            scopes=_strings(value["scopes"]),
            roles=_strings(value["roles"]),
            metadata=_mapping(value["metadata"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise _record_error(store_name, "Redis consumer record is invalid") from exc


def _decode_credential(raw: Any, *, store_name: str) -> Credential:
    value = _decode_json_object(raw, store_name=store_name, record="credential")
    _require_exact_fields(
        value,
        {
            "id",
            "consumer_id",
            "kind",
            "digest",
            "status",
            "scopes",
            "not_before",
            "expires_at",
            "metadata",
        },
        store_name=store_name,
        record="credential",
    )
    try:
        credential = Credential(
            id=_text(value["id"]),
            consumer_id=_text(value["consumer_id"]),
            kind=cast(Any, _text(value["kind"])),
            digest=_text(value["digest"]),
            status=cast(Any, _text(value["status"])),
            scopes=_strings(value["scopes"]),
            not_before=_datetime(value["not_before"]),
            expires_at=_datetime(value["expires_at"]),
            metadata=_mapping(value["metadata"]),
        )
        _validate_api_key_credential(credential)
        return credential
    except (KeyError, TypeError, ValueError) as exc:
        raise _record_error(store_name, "Redis credential record is invalid") from exc


def _decode_json_object(raw: Any, *, store_name: str, record: str) -> Mapping[str, Any]:
    try:
        parsed = json.loads(_decode_text(raw))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _record_error(store_name, f"Redis {record} record is invalid JSON") from exc
    if not isinstance(parsed, Mapping):
        raise _record_error(store_name, f"Redis {record} record must be an object")
    return cast(Mapping[str, Any], parsed)


def _require_exact_fields(
    value: Mapping[str, Any], fields: set[str], *, store_name: str, record: str
) -> None:
    if set(value) != fields:
        raise _record_error(store_name, f"Redis {record} record has an invalid schema")


def _decode_text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if not isinstance(value, str):
        raise TypeError("Redis value must be text")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("value must be non-empty trimmed text")
    return value


def _nullable_text(value: Any) -> str | None:
    if value is None:
        return None
    return _text(value)


def _bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise TypeError("value must be boolean")
    return value


def _strings(value: Any) -> frozenset[str]:
    if not isinstance(value, list):
        raise TypeError("value must be a list")
    result = frozenset(_text(item) for item in value)
    if len(result) != len(value):
        raise ValueError("value contains duplicates")
    return result


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("value must be an object")
    return cast(Mapping[str, Any], value)


def _datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(_text(value).replace("Z", "+00:00"))


def _encode_datetime(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _validate_api_key_credential(credential: Credential) -> None:
    if credential.kind != "api_key":
        raise ValueError("Credential kind must be 'api_key'")
    # Local import avoids the auth package importing this store module through public exports.
    from enterpipelite.security.auth.api_key import parse_api_key_digest

    parse_api_key_digest(credential.digest)


def _record_error(store_name: str, message: str) -> SecurityConfigurationError:
    return SecurityConfigurationError(message, details={"store": store_name})


plugin = create_store
