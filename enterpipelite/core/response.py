from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field


class ErrorPayload(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ResponseMeta(BaseModel):
    execution_time_ms: float
    cache_hit: bool = False


class ResponseEnvelope(BaseModel):
    success: bool
    status_code: int
    data: Any = None
    error: ErrorPayload | None = None
    meta: ResponseMeta


@dataclass(frozen=True)
class EndpointResult:
    data: Any
    status_code: int = 200


def envelope_success(
    data: Any,
    *,
    status_code: int,
    execution_time_ms: float,
    cache_hit: bool = False,
) -> dict[str, Any]:
    return ResponseEnvelope(
        success=True,
        status_code=status_code,
        data=data,
        error=None,
        meta=ResponseMeta(
            execution_time_ms=round(execution_time_ms, 3),
            cache_hit=cache_hit,
        ),
    ).model_dump(mode="json")


def envelope_error(
    *,
    status_code: int,
    code: str,
    message: str,
    execution_time_ms: float,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return ResponseEnvelope(
        success=False,
        status_code=status_code,
        data=None,
        error=ErrorPayload(code=code, message=message, details=details or {}),
        meta=ResponseMeta(execution_time_ms=round(execution_time_ms, 3)),
    ).model_dump(mode="json")
