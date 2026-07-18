from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Request

from enterpipelite.core.exceptions import AuthenticationError, AuthorizationError
from enterpipelite.security import AuthRequirement, Consumer, ConsumerCredential, Credential
from enterpipelite.security.auth.api_key import (
    ApiKeyAuthProvider,
    api_key_digest,
    compare_api_key_digest,
    parse_api_key_digest,
)
from enterpipelite.security.stores.base import ConsumerStore


class MemoryStore(ConsumerStore):
    def __init__(self, pairs: list[ConsumerCredential]) -> None:
        super().__init__("memory")
        self.pairs = {pair.credential.digest: pair for pair in pairs}

    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        return next(
            (pair.consumer for pair in self.pairs.values() if pair.consumer.id == consumer_id), None
        )

    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        return self.pairs.get(identifier) if kind == "api_key" else None


def request(api_key: str | None) -> Request:
    headers = [] if api_key is None else [(b"x-api-key", api_key.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def pair(
    raw_key: str,
    *,
    pepper: str,
    consumer_id: str = "orders",
    credential_id: str = "orders-key-1",
    status: str = "active",
    consumer_enabled: bool = True,
    consumer_scopes: set[str] | None = None,
    credential_scopes: set[str] | None = None,
    not_before: datetime | None = None,
    expires_at: datetime | None = None,
) -> ConsumerCredential:
    consumer = Consumer(
        id=consumer_id,
        enabled=consumer_enabled,
        scopes=consumer_scopes or {"orders:read", "orders:write"},
    )
    credential = Credential(
        id=credential_id,
        consumer_id=consumer_id,
        digest=api_key_digest(raw_key, pepper=pepper),
        status=status,  # type: ignore[arg-type]
        scopes=credential_scopes or frozenset(),
        not_before=not_before,
        expires_at=expires_at,
    )
    return ConsumerCredential(consumer, credential)


def test_hmac_digest_is_versioned_strict_and_pepper_specific() -> None:
    digest = api_key_digest("dedicated-secret", pepper="pepper-a")

    assert digest.startswith("v1:")
    assert len(digest) == 67
    assert parse_api_key_digest(digest)[0] == "v1"
    assert compare_api_key_digest("dedicated-secret", digest, pepper="pepper-a") is True
    assert compare_api_key_digest("dedicated-secret", digest, pepper="pepper-b") is False
    assert "dedicated-secret" not in digest
    with pytest.raises(ValueError):
        parse_api_key_digest(digest.upper())


@pytest.mark.asyncio
async def test_provider_supports_named_consumers_and_two_keys_per_consumer(monkeypatch) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    key_one = pair("orders-one", pepper=pepper, credential_id="orders-key-1")
    key_two = pair("orders-two", pepper=pepper, credential_id="orders-key-2", status="retiring")
    billing = pair(
        "billing-only",
        pepper=pepper,
        consumer_id="billing",
        credential_id="billing-key-1",
        consumer_scopes={"billing:read"},
    )
    provider = ApiKeyAuthProvider(
        "partner-keys",
        store=MemoryStore([key_one, key_two, billing]),
        pepper_env="API_KEY_PEPPER",
    )

    principal_one = await provider.authenticate(
        request("orders-one"), AuthRequirement(provider="partner-keys", scopes={"orders:read"})
    )
    principal_two = await provider.authenticate(
        request("orders-two"), AuthRequirement(provider="partner-keys", scopes={"orders:read"})
    )
    billing_principal = await provider.authenticate(
        request("billing-only"), AuthRequirement(provider="partner-keys", scopes={"billing:read"})
    )

    assert principal_one is not None and principal_one.consumer_id == "orders"
    assert principal_one.credential_id == "orders-key-1"
    assert principal_one.cache_partition == "consumer:orders"
    assert principal_two is not None and principal_two.credential_id == "orders-key-2"
    assert billing_principal is not None and billing_principal.consumer_id == "billing"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["revoked"])
async def test_provider_rejects_revoked_credentials(monkeypatch, status: str) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    provider = ApiKeyAuthProvider(
        "keys",
        store=MemoryStore([pair("secret", pepper=pepper, status=status)]),
        pepper_env="API_KEY_PEPPER",
    )

    with pytest.raises(AuthenticationError):
        await provider.authenticate(request("secret"), AuthRequirement(provider="keys"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("not_before", "expires_at"),
    [
        (datetime.now(UTC) + timedelta(hours=1), None),
        (None, datetime.now(UTC) - timedelta(hours=1)),
    ],
)
async def test_provider_rejects_credentials_outside_time_window(
    monkeypatch, not_before: datetime | None, expires_at: datetime | None
) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    provider = ApiKeyAuthProvider(
        "keys",
        store=MemoryStore(
            [
                pair(
                    "secret",
                    pepper=pepper,
                    not_before=not_before,
                    expires_at=expires_at,
                )
            ]
        ),
        pepper_env="API_KEY_PEPPER",
    )

    with pytest.raises(AuthenticationError):
        await provider.authenticate(request("secret"), AuthRequirement(provider="keys"))


@pytest.mark.asyncio
async def test_provider_scope_narrowing_and_generic_errors(monkeypatch) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    stored = pair(
        "scope-secret",
        pepper=pepper,
        consumer_scopes={"read", "write"},
        credential_scopes={"read"},
    )
    provider = ApiKeyAuthProvider("keys", store=MemoryStore([stored]), pepper_env="API_KEY_PEPPER")

    principal = await provider.authenticate(
        request("scope-secret"), AuthRequirement(provider="keys", scopes={"read"})
    )
    assert principal is not None and principal.scopes == frozenset({"read"})
    with pytest.raises(AuthorizationError) as denied:
        await provider.authenticate(
            request("scope-secret"), AuthRequirement(provider="keys", scopes={"write"})
        )
    assert "scope-secret" not in str(denied.value.details)

    with pytest.raises(AuthenticationError) as invalid:
        await provider.authenticate(request("wrong"), AuthRequirement(provider="keys"))
    assert invalid.value.details == {}
    assert invalid.value.headers == {"WWW-Authenticate": 'ApiKey header="X-API-Key"'}


def test_provider_openapi_definition_is_api_key_header() -> None:
    provider = ApiKeyAuthProvider("partner-keys", store=MemoryStore([]))
    definition = provider.openapi_definition()

    assert definition.name == "PartnerKeysApiKey"
    assert dict(definition.scheme) == {"type": "apiKey", "in": "header", "name": "X-API-Key"}
