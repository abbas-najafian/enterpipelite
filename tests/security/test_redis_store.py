from __future__ import annotations

import json
from typing import Any

import pytest

from enterpipelite.core.exceptions import AuthProviderUnavailableError, SecurityConfigurationError
from enterpipelite.security import Consumer, Credential
from enterpipelite.security.auth.api_key import api_key_digest
from enterpipelite.security.stores.redis import RedisConsumerStore


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.get_calls: list[str] = []
        self.eval_calls: list[tuple[int, tuple[Any, ...]]] = []
        self.closed = False

    async def get(self, key: str) -> Any:
        self.get_calls.append(key)
        return self.values.get(key)

    async def set(self, key: str, value: Any) -> bool:
        self.values[key] = value
        return True

    async def eval(self, script: str, numkeys: int, *values: Any) -> str:
        del script
        self.eval_calls.append((numkeys, values))
        keys = values[:numkeys]
        args = values[numkeys:]
        if numkeys == 3:
            consumer_key, credential_key, digest_key = keys
            credential_id, consumer_id, digest, encoded, prefix = args
            if consumer_key not in self.values:
                return "missing_consumer"
            digest_owner = self.values.get(digest_key)
            if digest_owner is not None and digest_owner != credential_id:
                return "digest_conflict"
            existing_raw = self.values.get(credential_key)
            if existing_raw is not None:
                existing = json.loads(existing_raw)
                if existing["consumer_id"] != consumer_id:
                    return "credential_conflict"
                old_digest = existing["digest"]
                if old_digest != digest:
                    old_key = f"{prefix}digest:{old_digest}"
                    if self.values.get(old_key) == credential_id:
                        self.values.pop(old_key)
            self.values[credential_key] = encoded
            self.values[digest_key] = credential_id
            return "ok"
        credential_key = keys[0]
        credential_id, prefix = args
        raw = self.values.get(credential_key)
        if raw is None:
            return "missing"
        credential = json.loads(raw)
        credential["status"] = "revoked"
        self.values[credential_key] = json.dumps(credential, separators=(",", ":"))
        self.values[f"{prefix}digest:{credential['digest']}"] = credential_id
        return "ok"

    async def aclose(self) -> None:
        self.closed = True


class FailingRedis(FakeRedis):
    async def get(self, key: str) -> Any:
        raise RuntimeError("redis unavailable")

    async def eval(self, script: str, numkeys: int, *values: Any) -> str:
        raise RuntimeError("redis unavailable")


@pytest.mark.asyncio
async def test_redis_store_rotation_lookup_and_revoke_use_atomic_scripts() -> None:
    client = FakeRedis()
    store = RedisConsumerStore(
        "redis-consumers", url_env="REDIS_URL", key_prefix="auth:", client=client
    )
    consumer = Consumer(id="orders", scopes={"read", "write"})
    first = Credential(
        id="key-1",
        consumer_id="orders",
        digest=api_key_digest("first", pepper="pepper"),
        scopes={"read"},
    )
    second = Credential(
        id="key-2",
        consumer_id="orders",
        digest=api_key_digest("second", pepper="pepper"),
        status="retiring",
    )

    await store.upsert_consumer(consumer)
    await store.put_credential(first)
    await store.put_credential(second)
    resolved = await store.get_credential("api_key", second.digest)

    assert resolved is not None
    assert resolved.consumer.id == "orders"
    assert resolved.credential.id == "key-2"
    assert resolved.effective_scopes == frozenset({"read", "write"})
    assert client.get_calls[-3:] == [
        f"auth:digest:{second.digest}",
        "auth:credential:key-2",
        "auth:consumer:orders",
    ]
    assert [call[0] for call in client.eval_calls] == [3, 3]

    await store.revoke_credential("key-2")
    revoked = await store.get_credential("api_key", second.digest)
    assert revoked is not None and revoked.credential.status == "revoked"
    assert client.eval_calls[-1][0] == 1


@pytest.mark.asyncio
async def test_redis_store_replaces_digest_index_atomically_on_rotation() -> None:
    client = FakeRedis()
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=client)
    await store.upsert_consumer(Consumer(id="orders"))
    old = Credential(
        id="key-1", consumer_id="orders", digest=api_key_digest("old", pepper="pepper")
    )
    new = Credential(
        id="key-1", consumer_id="orders", digest=api_key_digest("new", pepper="pepper")
    )
    await store.put_credential(old)
    await store.put_credential(new)

    assert await store.get_credential("api_key", old.digest) is None
    assert await store.get_credential("api_key", new.digest) is not None
    assert len(client.eval_calls) == 2


@pytest.mark.asyncio
async def test_redis_store_rejects_malformed_digest_before_write() -> None:
    client = FakeRedis()
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=client)
    await store.upsert_consumer(Consumer(id="orders"))
    credential = Credential(id="key-1", consumer_id="orders", digest="not-a-versioned-digest")

    with pytest.raises(ValueError):
        await store.put_credential(credential)
    assert client.eval_calls == []


@pytest.mark.asyncio
async def test_redis_store_rejects_malformed_digest_when_decoding() -> None:
    client = FakeRedis()
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=client)
    await store.upsert_consumer(Consumer(id="orders"))
    digest = "v1:" + "a" * 64
    client.values[f"enterpipelite:security:digest:{digest}"] = "key-1"
    client.values["enterpipelite:security:credential:key-1"] = json.dumps(
        {
            "id": "key-1",
            "consumer_id": "orders",
            "kind": "api_key",
            "digest": "malformed",
            "status": "active",
            "scopes": [],
            "not_before": None,
            "expires_at": None,
            "metadata": {},
        }
    )

    with pytest.raises(SecurityConfigurationError):
        await store.get_credential("api_key", digest)


@pytest.mark.asyncio
async def test_redis_store_atomic_conflicts_do_not_overwrite_indexes() -> None:
    client = FakeRedis()
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=client)
    await store.upsert_consumer(Consumer(id="orders"))
    await store.upsert_consumer(Consumer(id="billing"))
    digest = api_key_digest("shared", pepper="pepper")
    await store.put_credential(Credential(id="orders-key", consumer_id="orders", digest=digest))

    with pytest.raises(ValueError, match="digest is already assigned"):
        await store.put_credential(
            Credential(id="billing-key", consumer_id="billing", digest=digest)
        )
    resolved = await store.get_credential("api_key", digest)
    assert resolved is not None and resolved.consumer.id == "orders"


@pytest.mark.asyncio
async def test_redis_runtime_outage_is_not_invalid_credentials() -> None:
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=FailingRedis())

    with pytest.raises(AuthProviderUnavailableError):
        await store.get_credential("api_key", "v1:" + "a" * 64)


@pytest.mark.asyncio
async def test_redis_mutation_outage_is_provider_unavailable() -> None:
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=FailingRedis())
    credential = Credential(
        id="key-1",
        consumer_id="orders",
        digest=api_key_digest("key", pepper="pepper"),
    )

    with pytest.raises(AuthProviderUnavailableError):
        await store.put_credential(credential)


@pytest.mark.asyncio
async def test_injected_client_is_not_closed() -> None:
    client = FakeRedis()
    store = RedisConsumerStore("redis-consumers", url_env="REDIS_URL", client=client)

    await store.close()

    assert client.closed is False
