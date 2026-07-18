from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from enterpipelite.security.models import RateLimitDecision, RateLimitRequest

from .base import RateLimiter

Clock = Callable[[], float | datetime]


@dataclass
class _Window:
    count: int
    resets_at: float


class InMemoryRateLimiter(RateLimiter):
    """Concurrency-safe fixed-window limiter for one application process."""

    def __init__(self, name: str, *, clock: Clock | None = None) -> None:
        super().__init__(name)
        self._clock = clock or _utc_now
        self._windows: dict[str, _Window] = {}
        self._lock = asyncio.Lock()

    async def check(self, request: RateLimitRequest) -> RateLimitDecision:
        now, wall_now = self._read_clock()
        window_seconds = request.policy.window_seconds
        async with self._lock:
            self._remove_expired(now)
            window = self._windows.get(request.key)
            if window is None:
                window = _Window(count=0, resets_at=now + window_seconds)
                self._windows[request.key] = window
            window.count += request.cost
            reset_after = max(0.0, window.resets_at - now)
            count = window.count

        limit = request.policy.requests
        allowed = count <= limit
        remaining = max(0, limit - min(count, limit))
        reset_at = wall_now + timedelta(seconds=reset_after)
        retry_after = None if allowed else reset_after
        return RateLimitDecision(
            allowed=allowed,
            limit=limit,
            remaining=remaining,
            reset_after=reset_after,
            reset_at=reset_at,
            retry_after=retry_after,
            headers=_rate_limit_headers(limit, remaining, reset_after, retry_after),
        )

    def _read_clock(self) -> tuple[float, datetime]:
        value = self._clock()
        if isinstance(value, datetime):
            normalized = (
                value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
            )
            return normalized.timestamp(), normalized
        return float(value), datetime.now(UTC)

    def _remove_expired(self, now: float) -> None:
        expired = [key for key, window in self._windows.items() if now >= window.resets_at]
        for key in expired:
            del self._windows[key]


def create_limiter(name: str, config: Mapping[str, Any]) -> InMemoryRateLimiter:
    return InMemoryRateLimiter(name)


def _rate_limit_headers(
    limit: int,
    remaining: int,
    reset_after: float,
    retry_after: float | None,
) -> Mapping[str, str]:
    headers = {
        "RateLimit-Limit": str(limit),
        "RateLimit-Remaining": str(remaining),
        "RateLimit-Reset": str(max(0, math.ceil(reset_after))),
    }
    if retry_after is not None:
        headers["Retry-After"] = str(max(0, math.ceil(retry_after)))
    return headers


def _utc_now() -> datetime:
    return datetime.now(UTC)


plugin = create_limiter
