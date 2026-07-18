from __future__ import annotations

from time import perf_counter
from typing import Any

from fastapi import Request

REQUEST_START_STATE_KEY = "enterpipe_started_at"


def mark_request_start(request: Request) -> None:
    setattr(request.state, REQUEST_START_STATE_KEY, perf_counter())


def elapsed_ms_from_request(request: Request) -> float:
    started_at = getattr(request.state, REQUEST_START_STATE_KEY, None)
    if started_at is None:
        return 0.0
    return (perf_counter() - float(started_at)) * 1000


def report_exception(exc: Exception, *, reporter: Any | None = None) -> None:
    if reporter is not None:
        reporter.capture_exception(exc)
