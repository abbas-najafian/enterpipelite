from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any, Literal


def _empty_mapping() -> Mapping[str, Any]:
    return MappingProxyType({})


def _freeze_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(value))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, init=False)
class Consumer:
    id: str
    display_name: str | None
    enabled: bool
    scopes: frozenset[str]
    metadata: Mapping[str, Any]
    roles: frozenset[str]

    def __init__(
        self,
        id: str,
        display_name: str | None = None,
        enabled: bool = True,
        scopes: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
        metadata: Mapping[str, Any] | None = None,
        *,
        name: str | None = None,
        active: bool | None = None,
        roles: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
    ) -> None:
        consumer_id = id.strip()
        if not consumer_id:
            raise ValueError("Consumer id cannot be empty")
        if display_name is not None and name is not None and display_name != name:
            raise ValueError("Consumer display_name and name aliases disagree")
        if active is not None:
            enabled = active
        object.__setattr__(self, "id", consumer_id)
        object.__setattr__(self, "display_name", display_name if display_name is not None else name)
        object.__setattr__(self, "enabled", bool(enabled))
        object.__setattr__(self, "scopes", frozenset(scopes))
        object.__setattr__(self, "metadata", _freeze_mapping(metadata or {}))
        object.__setattr__(self, "roles", frozenset(roles))

    @property
    def name(self) -> str | None:
        return self.display_name

    @property
    def active(self) -> bool:
        return self.enabled


CredentialStatus = Literal["active", "retiring", "revoked"]


@dataclass(frozen=True, init=False)
class Credential:
    id: str
    consumer_id: str
    kind: Literal["api_key"]
    digest: str
    status: CredentialStatus
    scopes: frozenset[str]
    not_before: datetime | None
    expires_at: datetime | None
    metadata: Mapping[str, Any]

    def __init__(
        self,
        id: str,
        consumer_id: str,
        digest: str,
        kind: Literal["api_key"] = "api_key",
        status: CredentialStatus = "active",
        scopes: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
        not_before: datetime | None = None,
        expires_at: datetime | None = None,
        metadata: Mapping[str, Any] | None = None,
        *,
        identifier: str | None = None,
        active: bool | None = None,
        valid_from: datetime | None = None,
    ) -> None:
        credential_id = id.strip()
        if not credential_id:
            raise ValueError("Credential id cannot be empty")
        if kind != "api_key":
            raise ValueError("Credential kind must be 'api_key'")
        if digest and identifier is not None and digest != identifier:
            raise ValueError("Credential digest and identifier aliases disagree")
        digest = digest or identifier or ""
        if not digest:
            raise ValueError("Credential digest cannot be empty")
        if active is not None:
            status = "active" if active else "revoked"
        if status not in {"active", "retiring", "revoked"}:
            raise ValueError("Credential status is invalid")
        if not_before is not None and valid_from is not None and not_before != valid_from:
            raise ValueError("Credential not_before and valid_from aliases disagree")
        not_before = not_before if not_before is not None else valid_from
        normalized_not_before = _as_utc(not_before) if not_before is not None else None
        normalized_expires_at = _as_utc(expires_at) if expires_at is not None else None
        if (
            normalized_not_before is not None
            and normalized_expires_at is not None
            and normalized_expires_at <= normalized_not_before
        ):
            raise ValueError("Credential expires_at must be later than not_before")
        object.__setattr__(self, "id", credential_id)
        object.__setattr__(self, "consumer_id", consumer_id.strip())
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "digest", digest)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "scopes", frozenset(scopes))
        object.__setattr__(self, "not_before", normalized_not_before)
        object.__setattr__(self, "expires_at", normalized_expires_at)
        object.__setattr__(self, "metadata", _freeze_mapping(metadata or {}))

    def is_valid_at(self, at: datetime | None = None) -> bool:
        moment = _as_utc(at or datetime.now(UTC))
        if self.status not in {"active", "retiring"}:
            return False
        if self.not_before is not None and moment < self.not_before:
            return False
        return self.expires_at is None or moment < self.expires_at

    @property
    def identifier(self) -> str:
        return self.digest

    @property
    def active(self) -> bool:
        return self.status in {"active", "retiring"}

    @property
    def valid_from(self) -> datetime | None:
        return self.not_before

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and datetime.now(UTC) >= self.expires_at


@dataclass(frozen=True)
class ConsumerCredential:
    consumer: Consumer
    credential: Credential

    def __post_init__(self) -> None:
        if self.credential.consumer_id and self.credential.consumer_id != self.consumer.id:
            raise ValueError("Credential consumer_id does not match consumer")

    def is_valid_at(self, at: datetime | None = None) -> bool:
        return self.consumer.enabled and self.credential.is_valid_at(at)

    @property
    def effective_scopes(self) -> frozenset[str]:
        if not self.credential.scopes:
            return self.consumer.scopes
        return self.consumer.scopes.intersection(self.credential.scopes)


@dataclass(frozen=True)
class Principal:
    subject: str
    provider: str
    consumer_id: str | None = None
    credential_id: str | None = None
    cache_partition: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    roles: frozenset[str] = field(default_factory=frozenset)
    claims: Mapping[str, Any] = field(default_factory=_empty_mapping)
    authenticated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        object.__setattr__(self, "scopes", frozenset(self.scopes))
        object.__setattr__(self, "roles", frozenset(self.roles))
        object.__setattr__(self, "claims", _freeze_mapping(self.claims))
        object.__setattr__(self, "authenticated_at", _as_utc(self.authenticated_at))
        if self.cache_partition is None and self.consumer_id is not None:
            object.__setattr__(self, "cache_partition", self.consumer_id)


@dataclass(frozen=True, init=False)
class AuthRequirement:
    provider: str
    scopes: frozenset[str]
    roles: frozenset[str]
    optional: bool

    def __init__(
        self,
        provider: str | None = None,
        scopes: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
        roles: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
        optional: bool = False,
        *,
        providers: Sequence[str] | str | None = None,
    ) -> None:
        if provider is not None and providers is not None:
            raise ValueError("Endpoint auth accepts only one provider; use provider='name'")
        if providers is not None:
            provider_aliases = (providers,) if isinstance(providers, str) else tuple(providers)
            normalized_aliases = tuple(item.strip() for item in provider_aliases)
            if len(normalized_aliases) != 1 or not normalized_aliases[0]:
                raise ValueError("Endpoint auth requires exactly one provider; use provider='name'")
            warnings.warn(
                "AuthRequirement.providers is deprecated; use provider='name'",
                DeprecationWarning,
                stacklevel=2,
            )
            provider = normalized_aliases[0]
        normalized_provider = provider.strip() if provider else ""
        if not normalized_provider:
            raise ValueError("Endpoint auth requires exactly one provider; use provider='name'")
        object.__setattr__(self, "provider", normalized_provider)
        object.__setattr__(self, "scopes", frozenset(scopes))
        object.__setattr__(self, "roles", frozenset(roles))
        object.__setattr__(self, "optional", optional)

    @property
    def providers(self) -> tuple[str, ...]:
        warnings.warn(
            "AuthRequirement.providers is deprecated; use provider",
            DeprecationWarning,
            stacklevel=2,
        )
        return (self.provider,)


RateLimitPartition = Literal["consumer", "principal"]
LegacyRateLimitPartition = Literal["consumer", "principal", "ip", "global"]


@dataclass(frozen=True, init=False)
class RateLimitPolicy:
    requests: int
    window_seconds: float
    limiter: str
    partition_by: LegacyRateLimitPartition
    bucket: str | None
    metadata: Mapping[str, Any]
    name: str

    def __init__(
        self,
        requests: int | None = None,
        window_seconds: float = 60.0,
        partition_by: RateLimitPartition = "consumer",
        bucket: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        *,
        limit: int | None = None,
        key: LegacyRateLimitPartition | None = None,
        name: str | None = None,
        limiter: str = "default",
    ) -> None:
        if requests is None:
            requests = limit
        elif limit is not None and requests != limit:
            raise ValueError("Rate-limit requests and limit aliases disagree")
        if requests is None or requests <= 0:
            raise ValueError("Rate-limit policy requests must be positive")
        if window_seconds <= 0:
            raise ValueError("Rate-limit policy window must be positive")
        normalized_partition: LegacyRateLimitPartition = key or partition_by
        if normalized_partition not in {"consumer", "principal", "ip", "global"}:
            raise ValueError("Rate-limit partition_by is invalid")
        normalized_bucket = bucket.strip() if bucket is not None else None
        if normalized_bucket == "":
            raise ValueError("Rate-limit bucket cannot be empty")
        normalized_limiter = limiter.strip()
        if not normalized_limiter:
            raise ValueError("Rate-limit limiter cannot be empty")
        normalized_name = name.strip() if name is not None else normalized_bucket or "default"
        if not normalized_name:
            raise ValueError("Rate-limit policy name cannot be empty")
        object.__setattr__(self, "requests", requests)
        object.__setattr__(self, "window_seconds", float(window_seconds))
        object.__setattr__(self, "limiter", normalized_limiter)
        object.__setattr__(self, "partition_by", normalized_partition)
        object.__setattr__(self, "bucket", normalized_bucket)
        object.__setattr__(self, "metadata", _freeze_mapping(metadata or {}))
        object.__setattr__(self, "name", normalized_name)

    @property
    def limit(self) -> int:
        return self.requests

    @property
    def key(self) -> LegacyRateLimitPartition:
        return self.partition_by


@dataclass(frozen=True)
class AuthOpenAPIDefinition:
    name: str
    scheme: Mapping[str, Any]
    scopes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "scheme", _freeze_mapping(self.scheme))
        object.__setattr__(self, "scopes", MappingProxyType(dict(self.scopes)))


@dataclass(frozen=True)
class AuthProviderCapabilities:
    supports_authentication: bool = True
    supports_authorization: bool = True
    supports_challenge: bool = False
    supports_openapi: bool = False


@dataclass(frozen=True)
class RateLimitRequest:
    policy: RateLimitPolicy
    key: str
    principal: Principal | None = None
    cost: int = 1
    metadata: Mapping[str, Any] = field(default_factory=_empty_mapping)

    def __post_init__(self) -> None:
        if self.cost <= 0:
            raise ValueError("Rate-limit request cost must be positive")
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata))


@dataclass(frozen=True, init=False)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_after: float
    reset_at: datetime
    retry_after: float | None
    headers: Mapping[str, str]

    def __init__(
        self,
        allowed: bool,
        limit: int,
        remaining: int,
        reset_after: float | None = None,
        reset_at: datetime | None = None,
        retry_after: float | None = None,
        headers: Mapping[str, str] | None = None,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        if limit <= 0:
            raise ValueError("Rate-limit decision limit must be positive")
        if remaining < 0:
            raise ValueError("Rate-limit decision remaining cannot be negative")
        if reset_after is None and reset_at is None:
            raise ValueError("Rate-limit decision requires reset_after or reset_at")
        normalized_reset_at = _as_utc(reset_at) if reset_at is not None else None
        if reset_after is None:
            if normalized_reset_at is None:  # pragma: no cover - guarded above
                raise ValueError("Rate-limit decision requires reset_after or reset_at")
            reset_after = max(0.0, (normalized_reset_at - datetime.now(UTC)).total_seconds())
        if reset_after < 0:
            raise ValueError("Rate-limit decision reset_after cannot be negative")
        if normalized_reset_at is None:
            normalized_reset_at = datetime.now(UTC) + timedelta(seconds=reset_after)
        if (
            retry_after is not None
            and retry_after_seconds is not None
            and retry_after != retry_after_seconds
        ):
            raise ValueError("Rate-limit retry aliases disagree")
        normalized_retry = retry_after if retry_after is not None else retry_after_seconds
        if normalized_retry is not None and normalized_retry < 0:
            raise ValueError("Rate-limit decision retry_after cannot be negative")
        object.__setattr__(self, "allowed", allowed)
        object.__setattr__(self, "limit", limit)
        object.__setattr__(self, "remaining", remaining)
        object.__setattr__(self, "reset_after", float(reset_after))
        object.__setattr__(self, "reset_at", normalized_reset_at)
        object.__setattr__(self, "retry_after", normalized_retry)
        object.__setattr__(self, "headers", _freeze_mapping(headers or {}))

    @property
    def retry_after_seconds(self) -> float | None:
        return self.retry_after
