from __future__ import annotations

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from enterpipelite import EnterPipeApp, Principal, get
from enterpipelite.security import (
    ApiKeyAuthProvider,
    Consumer,
    ConsumerCredential,
    Credential,
    SecurityRegistry,
    api_key_digest,
)
from enterpipelite.security.stores.base import ConsumerStore


class MemoryStore(ConsumerStore):
    def __init__(self, pair: ConsumerCredential) -> None:
        super().__init__("memory")
        self.pair = pair

    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        return self.pair.consumer if self.pair.consumer.id == consumer_id else None

    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        if kind == "api_key" and self.pair.credential.digest == identifier:
            return self.pair
        return None


def test_named_api_key_auth_allows_configured_consumer(monkeypatch: MonkeyPatch) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    consumer = Consumer(id="items-client", scopes={"items:read"})
    credential = Credential(
        id="items-key",
        consumer_id=consumer.id,
        digest=api_key_digest("secret", pepper=pepper),
    )
    security_registry = SecurityRegistry()
    security_registry.auth.register(
        ApiKeyAuthProvider(
            "items-keys",
            store=MemoryStore(ConsumerCredential(consumer, credential)),
            pepper_env="API_KEY_PEPPER",
        )
    )

    @get("/secure", auth={"provider": "items-keys", "scopes": ["items:read"]})
    async def secure(principal: Principal) -> dict[str, str | None]:
        return {"consumer_id": principal.consumer_id}

    client = TestClient(EnterPipeApp(security_registry=security_registry).build())

    allowed = client.get("/secure", headers={"X-API-Key": "secret"})
    missing = client.get("/secure")

    assert allowed.status_code == 200
    assert allowed.json()["data"] == {"consumer_id": "items-client"}
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == 'ApiKey header="X-API-Key"'
