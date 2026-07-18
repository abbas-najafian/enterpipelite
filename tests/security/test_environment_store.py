from __future__ import annotations

import json

import pytest

from enterpipelite.core.exceptions import SecurityConfigurationError
from enterpipelite.security.auth.api_key import api_key_digest
from enterpipelite.security.stores.environment import EnvironmentConsumerStore


def payload(pepper: str) -> dict[str, object]:
    return {
        "consumers": [
            {
                "id": "orders",
                "display_name": "Orders service",
                "enabled": True,
                "scopes": ["orders:read", "orders:write"],
                "metadata": {"team": "commerce"},
                "credentials": [
                    {
                        "id": "orders-key-1",
                        "digest": api_key_digest("orders-one", pepper=pepper),
                        "status": "active",
                    },
                    {
                        "id": "orders-key-2",
                        "digest": api_key_digest("orders-two", pepper=pepper),
                        "status": "retiring",
                        "scopes": ["orders:read"],
                    },
                ],
            },
            {
                "id": "billing",
                "enabled": True,
                "scopes": ["billing:read"],
                "credentials": [
                    {
                        "id": "billing-key-1",
                        "digest": api_key_digest("billing-only", pepper=pepper),
                        "status": "active",
                    }
                ],
            },
        ]
    }


@pytest.mark.asyncio
async def test_environment_store_loads_multiple_consumers_and_direct_digests(monkeypatch) -> None:
    pepper = "pepper"
    raw = json.dumps(payload(pepper))
    monkeypatch.setenv("NAMED_CONSUMERS", raw)
    store = EnvironmentConsumerStore("env-consumers", consumers_env="NAMED_CONSUMERS")
    orders_two = api_key_digest("orders-two", pepper=pepper)

    resolved = await store.get_credential("api_key", orders_two)

    assert resolved is not None
    assert resolved.consumer.id == "orders"
    assert resolved.credential.id == "orders-key-2"
    assert resolved.effective_scopes == frozenset({"orders:read"})
    assert "orders-two" not in raw


@pytest.mark.asyncio
async def test_environment_store_lazily_reloads_when_raw_env_changes(monkeypatch) -> None:
    pepper = "pepper"
    first = payload(pepper)
    monkeypatch.setenv("NAMED_CONSUMERS", json.dumps(first))
    store = EnvironmentConsumerStore("env-consumers", consumers_env="NAMED_CONSUMERS")
    assert await store.get_consumer("billing") is not None

    second = payload(pepper)
    second["consumers"] = [second["consumers"][0]]  # type: ignore[index]
    monkeypatch.setenv("NAMED_CONSUMERS", json.dumps(second))

    assert await store.get_consumer("billing") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("duplicate", ["consumer", "credential", "digest"])
async def test_environment_store_rejects_duplicates(monkeypatch, duplicate: str) -> None:
    pepper = "pepper"
    data = payload(pepper)
    consumers = data["consumers"]  # type: ignore[assignment]
    if duplicate == "consumer":
        consumers.append(dict(consumers[0]))
    elif duplicate == "credential":
        consumers[1]["credentials"][0]["id"] = "orders-key-1"
    else:
        consumers[1]["credentials"][0]["digest"] = consumers[0]["credentials"][0]["digest"]
    monkeypatch.setenv("NAMED_CONSUMERS", json.dumps(data))
    store = EnvironmentConsumerStore("env-consumers", consumers_env="NAMED_CONSUMERS")

    with pytest.raises(SecurityConfigurationError):
        await store.get_consumer("orders")


@pytest.mark.asyncio
async def test_environment_store_rejects_plaintext_key_fields(monkeypatch) -> None:
    data = payload("pepper")
    data["consumers"][0]["credentials"][0]["api_key"] = "must-not-appear"  # type: ignore[index]
    monkeypatch.setenv("NAMED_CONSUMERS", json.dumps(data))
    store = EnvironmentConsumerStore("env-consumers", consumers_env="NAMED_CONSUMERS")

    with pytest.raises(SecurityConfigurationError) as raised:
        await store.get_consumer("orders")
    assert "must-not-appear" not in str(raised.value.details)
