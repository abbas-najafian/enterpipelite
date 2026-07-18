from __future__ import annotations

from abc import ABC, abstractmethod

from enterpipelite.security.lifecycle import SecurityComponent
from enterpipelite.security.models import RateLimitDecision, RateLimitRequest


class RateLimiter(SecurityComponent, ABC):
    """Contract implemented by local or distributed rate limiters."""

    @abstractmethod
    async def check(self, request: RateLimitRequest) -> RateLimitDecision:
        raise NotImplementedError
