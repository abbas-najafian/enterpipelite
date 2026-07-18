from __future__ import annotations

import importlib
import inspect
import math
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from enterpipelite.core.exceptions import (
    RateLimiterUnavailableError,
    SecurityConfigurationError,
)
from enterpipelite.security.models import RateLimitDecision, RateLimitRequest

from .base import RateLimiter
from .memory import _rate_limit_headers

_FIXED_WINDOW_SCRIPT = """
local is_new = redis.call("EXISTS", KEYS[1]) == 0
local count = redis.call("INCRBY", KEYS[1], ARGV[1])
if is_new then
    redis.call("PEXPIRE", KEYS[1], ARGV[2])
end
local ttl = redis.call("PTTL", KEYS[1])
return {count, ttl}
""".strip()


class RedisRateLimiter(RateLimiter):
    """Distributed fixed-window limiter backed by one atomic Redis script."""

    def __init__(
        self,
        name: str,
        *,
        url_env: str,
        key_prefix: str = "enterpipelite:rate_limit:",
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
        url = os.getenv(self.url_env, "").strip()
        if not url:
            raise RateLimiterUnavailableError(
                "Redis rate limiter URL environment variable is not set",
                details={"limiter": self.name, "env": self.url_env},
            )
        try:
            redis_asyncio = importlib.import_module("redis.asyncio")
            self._client = redis_asyncio.Redis.from_url(url)
        except RateLimiterUnavailableError:
            raise
        except ImportError as exc:  # pragma: no cover - depends on optional installation
            raise RateLimiterUnavailableError(
                "Redis rate limiter dependency is unavailable",
                details={"limiter": self.name, "dependency": "redis"},
            ) from exc
        except Exception as exc:
            raise RateLimiterUnavailableError(
                "Redis rate limiter could not be configured",
                details={"limiter": self.name, "operation": "connect"},
            ) from exc

    async def close(self) -> None:
        client = self._client
        if client is not None and self._owns_client:
            close = getattr(client, "aclose", None) or getattr(client, "close", None)
            if close is not None:
                try:
                    result = close()
                    if inspect.isawaitable(result):
                        await result
                except Exception as exc:
                    raise RateLimiterUnavailableError(
                        "Redis rate limiter could not close its client",
                        details={"limiter": self.name, "operation": "close"},
                    ) from exc
            self._client = None
        self.mark_disconnected()

    async def check(self, request: RateLimitRequest) -> RateLimitDecision:
        client = await self._configured_client()
        window_ms = max(1, math.ceil(request.policy.window_seconds * 1000))
        try:
            raw_result = await client.eval(
                _FIXED_WINDOW_SCRIPT,
                1,
                f"{self.key_prefix}{request.key}",
                request.cost,
                window_ms,
            )
            count, ttl_ms = _parse_script_result(raw_result)
        except RateLimiterUnavailableError:
            raise
        except Exception as exc:
            raise RateLimiterUnavailableError(
                "Redis rate limiter is unavailable",
                details={"limiter": self.name, "operation": "check"},
            ) from exc

        reset_after = max(0.0, ttl_ms / 1000.0)
        limit = request.policy.requests
        allowed = count <= limit
        remaining = max(0, limit - min(count, limit))
        retry_after = None if allowed else reset_after
        return RateLimitDecision(
            allowed=allowed,
            limit=limit,
            remaining=remaining,
            reset_after=reset_after,
            reset_at=datetime.now(UTC) + timedelta(seconds=reset_after),
            retry_after=retry_after,
            headers=_rate_limit_headers(limit, remaining, reset_after, retry_after),
        )

    async def _configured_client(self) -> Any:
        await self.ensure_connected()
        if self._client is None:  # pragma: no cover - lifecycle invariant
            raise RateLimiterUnavailableError(
                "Redis rate limiter client is not configured",
                details={"limiter": self.name},
            )
        return self._client


def create_limiter(name: str, config: Mapping[str, Any]) -> RedisRateLimiter:
    url_env = config.get("url_env")
    if url_env is None:
        raise SecurityConfigurationError(
            "Redis rate limiter requires url_env",
            details={"limiter": name},
        )
    return RedisRateLimiter(
        name,
        url_env=str(url_env),
        key_prefix=str(config.get("key_prefix", "enterpipelite:rate_limit:")),
    )


def _parse_script_result(value: Any) -> tuple[int, int]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise RateLimiterUnavailableError("Redis rate limiter returned an invalid result")
    result = value
    if len(result) != 2:
        raise RateLimiterUnavailableError("Redis rate limiter returned an invalid result")
    count = int(result[0])
    ttl_ms = int(result[1])
    if count < 0 or ttl_ms < 0:
        raise RateLimiterUnavailableError("Redis rate limiter returned an invalid result")
    return count, ttl_ms


plugin = create_limiter
