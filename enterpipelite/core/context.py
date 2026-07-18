from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from fastapi import Request

from enterpipelite.security.models import Principal

from .registry import EndpointDefinition


@dataclass
class RequestContext:
    request: Request
    endpoint: EndpointDefinition
    started_at: float = field(default_factory=perf_counter)
    principal: Principal | None = None
    client_id: str | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    cache_hit: bool = False
    state: dict[str, Any] = field(default_factory=dict)

    def elapsed_ms(self) -> float:
        return (perf_counter() - self.started_at) * 1000
