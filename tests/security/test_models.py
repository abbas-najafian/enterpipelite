from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from enterpipelite.security import (
    AuthRequirement,
    Consumer,
    ConsumerCredential,
    Credential,
    Principal,
    RateLimitPolicy,
)


def test_consumer_and_principal_use_stable_identity_fields() -> None:
    consumer = Consumer(
        id="billing-service",
        display_name="Billing",
        enabled=True,
        scopes={"invoices:read", "invoices:write"},
        metadata={"team": "finance"},
    )
    principal = Principal(
        subject=consumer.id,
        provider="partner-keys",
        consumer_id=consumer.id,
        credential_id="billing-key-2026",
    )

    assert consumer.name == "Billing"
    assert consumer.active is True
    assert principal.credential_id == "billing-key-2026"
    assert principal.cache_partition == "billing-service"


def test_credential_status_time_and_effective_scope_rules() -> None:
    now = datetime.now(UTC)
    consumer = Consumer(id="catalog", scopes={"read", "write"})
    retiring = Credential(
        id="key-2",
        consumer_id="catalog",
        digest="v1:" + "a" * 64,
        status="retiring",
        scopes={"read"},
        not_before=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=1),
    )
    revoked = Credential(
        id="key-1",
        consumer_id="catalog",
        digest="v1:" + "b" * 64,
        status="revoked",
    )

    assert retiring.is_valid_at(now) is True
    assert revoked.is_valid_at(now) is False
    assert ConsumerCredential(consumer, retiring).effective_scopes == frozenset({"read"})


def test_credential_rejects_invalid_lifecycle() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValueError):
        Credential(
            id="key",
            consumer_id="consumer",
            digest="v1:" + "a" * 64,
            not_before=now,
            expires_at=now,
        )


def test_auth_requirement_and_rate_limit_foundation_aliases() -> None:
    requirement = AuthRequirement(provider=" partner-keys ", scopes={"read"})
    policy = RateLimitPolicy(requests=10, window_seconds=30, partition_by="consumer", bucket="api")
    legacy_policy = RateLimitPolicy(name="legacy", limit=5, window_seconds=60, key="ip")

    assert requirement.provider == "partner-keys"
    with pytest.warns(DeprecationWarning):
        assert requirement.providers == ("partner-keys",)
    with pytest.warns(DeprecationWarning):
        alias = AuthRequirement(providers=["partner-keys"])
    assert alias.provider == "partner-keys"
    for providers in ([], [""], ["first", "second"]):
        with pytest.raises(ValueError, match="exactly one provider"):
            AuthRequirement(providers=providers)
    with pytest.raises(ValueError, match="only one provider"):
        AuthRequirement(provider="first", providers=["first"])
    with pytest.raises(ValueError, match="exactly one provider"):
        AuthRequirement()
    assert policy.limit == 10
    assert policy.key == "consumer"
    assert legacy_policy.requests == 5
    assert legacy_policy.partition_by == "ip"
