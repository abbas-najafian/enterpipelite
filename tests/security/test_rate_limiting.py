from __future__ import annotations

import asyncio
import importlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from enterpipelite.core.exceptions import (
    RateLimiterUnavailableError,
    SecurityConfigurationError,
)
from enterpipelite.security import (
    InMemoryRateLimiter,
    RateLimitPolicy,
    RateLimitRequest,
    RedisRateLimiter,
    SecurityRegistry,
    configure_security,
)
from enterpipelite.security.limits.redis import _FIXED_WINDOW_SCRIPT, create_limiter


class FakeClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.ttls: dict[str, int] = {}
        self.eval_calls: list[tuple[str, int, str, int, int]] = []
        self.closed = False

    async def eval(
        self, script: str, number_of_keys: int, key: str, cost: int, window_ms: int
    ) -> Sequence[int]:
        self.eval_calls.append((script, number_of_keys, key, cost, window_ms))
        is_new = key not in self.values
        self.values[key] = self.values.get(key, 0) + cost
        if is_new:
            self.ttls[key] = window_ms
        return [self.values[key], self.ttls[key]]

    async def aclose(self) -> None:
        self.closed = True


class FailingRedis(FakeRedis):
    async def eval(
        self, script: str, number_of_keys: int, key: str, cost: int, window_ms: int
    ) -> Sequence[int]:
        raise RuntimeError("redis unavailable")


def request(
    key: str = "endpoint:consumer",
    *,
    limit: int = 2,
    window_seconds: float = 10,
    cost: int = 1,
) -> RateLimitRequest:
    return RateLimitRequest(
        policy=RateLimitPolicy(
            requests=limit,
            window_seconds=window_seconds,
            partition_by="consumer",
        ),
        key=key,
        cost=cost,
    )


@pytest.mark.asyncio
async def test_memory_exact_boundary_headers_and_retry() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter("memory", clock=clock)

    first = await limiter.check(request())
    boundary = await limiter.check(request())
    rejected = await limiter.check(request())

    assert first.allowed is True and first.remaining == 1
    assert boundary.allowed is True and boundary.remaining == 0
    assert rejected.allowed is False and rejected.remaining == 0
    assert rejected.reset_after == 10
    assert rejected.retry_after == 10
    assert rejected.headers == {
        "RateLimit-Limit": "2",
        "RateLimit-Remaining": "0",
        "RateLimit-Reset": "10",
        "Retry-After": "10",
    }


@pytest.mark.asyncio
async def test_memory_resets_without_sleep_and_keys_are_independent() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter("memory", clock=clock)

    assert (await limiter.check(request("a", limit=1))).allowed is True
    assert (await limiter.check(request("a", limit=1))).allowed is False
    assert (await limiter.check(request("b", limit=1))).allowed is True

    clock.advance(10)

    reset = await limiter.check(request("a", limit=1))
    assert reset.allowed is True
    assert reset.remaining == 0
    assert reset.reset_at == clock.current + timedelta(seconds=10)


@pytest.mark.asyncio
async def test_memory_cost_and_concurrent_safety() -> None:
    limiter = InMemoryRateLimiter("memory", clock=FakeClock())
    cost_decision = await limiter.check(request("cost", limit=5, cost=3))
    assert cost_decision.allowed is True and cost_decision.remaining == 2

    decisions = await asyncio.gather(
        *(limiter.check(request("concurrent", limit=25)) for _ in range(100))
    )
    assert sum(decision.allowed for decision in decisions) == 25
    assert sum(not decision.allowed for decision in decisions) == 75
    assert all(decision.remaining >= 0 for decision in decisions)


@pytest.mark.asyncio
async def test_redis_eval_script_arguments_headers_and_retry() -> None:
    client = FakeRedis()
    limiter = RedisRateLimiter("redis", url_env="REDIS_URL", key_prefix="limit:", client=client)

    first = await limiter.check(request("safe-key", limit=2, window_seconds=2.5))
    rejected = await limiter.check(request("safe-key", limit=2, window_seconds=2.5, cost=2))

    assert first.allowed is True and first.remaining == 1
    assert rejected.allowed is False and rejected.retry_after == 2.5
    assert rejected.headers["RateLimit-Reset"] == "3"
    assert client.eval_calls == [
        (_FIXED_WINDOW_SCRIPT, 1, "limit:safe-key", 1, 2500),
        (_FIXED_WINDOW_SCRIPT, 1, "limit:safe-key", 2, 2500),
    ]
    assert "INCRBY" in _FIXED_WINDOW_SCRIPT
    assert "PEXPIRE" in _FIXED_WINDOW_SCRIPT
    assert "PTTL" in _FIXED_WINDOW_SCRIPT


@pytest.mark.asyncio
async def test_redis_runtime_failure_is_fail_closed() -> None:
    limiter = RedisRateLimiter("redis", url_env="REDIS_URL", client=FailingRedis())

    with pytest.raises(RateLimiterUnavailableError) as exc_info:
        await limiter.check(request())

    assert exc_info.value.status_code == 503


@pytest.mark.asyncio
async def test_redis_missing_env_and_dependency_are_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ABSENT_REDIS_URL", raising=False)
    limiter = RedisRateLimiter("redis", url_env="ABSENT_REDIS_URL")
    with pytest.raises(RateLimiterUnavailableError):
        await limiter.connect()

    original_import_module = importlib.import_module

    def missing_redis(name: str, package: str | None = None) -> Any:
        if name == "redis.asyncio":
            raise ImportError(name)
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", missing_redis)
    dependency_limiter = RedisRateLimiter("redis", url_env="REDIS_URL")
    with pytest.raises(RateLimiterUnavailableError):
        await dependency_limiter.connect()


def test_redis_factory_requires_environment_name() -> None:
    with pytest.raises(SecurityConfigurationError):
        create_limiter("redis", {})


def test_builtin_limiter_factories_and_exports_are_wired() -> None:
    registry = configure_security(
        SecurityRegistry(),
        {
            "rate_limiters": {
                "local": {"type": "in_memory"},
                "local-alias": {"type": "memory"},
                "shared": {"type": "redis", "url_env": "REDIS_URL"},
            }
        },
        include_entry_points=False,
    )

    assert isinstance(registry.limiters.get("local"), InMemoryRateLimiter)
    assert isinstance(registry.limiters.get("local-alias"), InMemoryRateLimiter)
    assert isinstance(registry.limiters.get("shared"), RedisRateLimiter)


@pytest.mark.asyncio
async def test_redis_closes_only_owned_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    injected = FakeRedis()
    injected_limiter = RedisRateLimiter("redis", url_env="REDIS_URL", client=injected)
    await injected_limiter.close()
    assert injected.closed is False

    owned = FakeRedis()

    class RedisFactory:
        @staticmethod
        def from_url(url: str) -> FakeRedis:
            assert url == "redis://example"
            return owned

    class RedisModule:
        Redis = RedisFactory

    monkeypatch.setenv("REDIS_URL", "redis://example")
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: RedisModule if name == "redis.asyncio" else importlib.import_module(name),
    )
    owned_limiter = RedisRateLimiter("redis", url_env="REDIS_URL")
    await owned_limiter.connect()
    await owned_limiter.close()
    assert owned.closed is True
