from __future__ import annotations

import asyncio
import inspect
import threading
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, TypeAlias, cast

from fastapi import FastAPI

from .exceptions import HealthConfigurationError

HealthStatus = Literal["pass", "fail", "timeout"]


class HealthState(StrEnum):
    STARTING = "starting"
    STARTED = "started"
    DRAINING = "draining"
    STOPPED = "stopped"


@dataclass(frozen=True)
class HealthCheckResult:
    healthy: bool

    @classmethod
    def pass_(cls) -> HealthCheckResult:
        return cls(True)

    @classmethod
    def fail(cls) -> HealthCheckResult:
        return cls(False)


HealthCallbackResult: TypeAlias = bool | HealthCheckResult
HealthCallback: TypeAlias = Callable[
    [FastAPI], HealthCallbackResult | Awaitable[HealthCallbackResult]
]


@dataclass(frozen=True)
class HealthCheck:
    name: str
    callback: HealthCallback
    timeout_seconds: float = 1.0

    def __post_init__(self) -> None:
        name = self.name.strip()
        if not name:
            raise HealthConfigurationError("Health check name cannot be empty")
        if self.timeout_seconds <= 0:
            raise HealthConfigurationError(
                "Health check timeout must be greater than zero",
                details={"check": name},
            )
        object.__setattr__(self, "name", name)


@dataclass(frozen=True)
class HealthConfig:
    liveness_path: str = "/health/live"
    startup_path: str = "/health/startup"
    readiness_path: str = "/health/ready"
    readiness_checks: tuple[HealthCheck, ...] = field(default_factory=tuple)
    include_in_schema: bool = False

    def __post_init__(self) -> None:
        paths = {
            "liveness_path": self.liveness_path,
            "startup_path": self.startup_path,
            "readiness_path": self.readiness_path,
        }
        normalized_paths: dict[str, str] = {}
        for field_name, raw_path in paths.items():
            path = raw_path.strip()
            if not path.startswith("/") or path == "/":
                raise HealthConfigurationError(
                    "Health path must start with '/' and cannot be the root path",
                    details={"field": field_name},
                )
            normalized_paths[field_name] = path
        if len(set(normalized_paths.values())) != len(normalized_paths):
            raise HealthConfigurationError("Health paths must be unique")
        checks = tuple(self.readiness_checks)
        names = [check.name for check in checks]
        if len(set(names)) != len(names):
            raise HealthConfigurationError("Health check names must be unique")
        for field_name, path in normalized_paths.items():
            object.__setattr__(self, field_name, path)
        object.__setattr__(self, "readiness_checks", checks)


class HealthController:
    def __init__(self, config: HealthConfig) -> None:
        self.config = config
        self._state = HealthState.STARTING
        self._lock = threading.Lock()

    @property
    def state(self) -> HealthState:
        with self._lock:
            return self._state

    def mark_started(self) -> None:
        with self._lock:
            if self._state == HealthState.STARTING:
                self._state = HealthState.STARTED

    def begin_draining(self) -> None:
        with self._lock:
            if self._state not in {HealthState.DRAINING, HealthState.STOPPED}:
                self._state = HealthState.DRAINING

    def mark_stopped(self) -> None:
        with self._lock:
            self._state = HealthState.STOPPED

    def liveness_payload(self) -> tuple[int, dict[str, Any]]:
        return 200, {"status": "alive"}

    def startup_payload(self) -> tuple[int, dict[str, Any]]:
        if self.state == HealthState.STARTED:
            return 200, {"status": "started"}
        return 503, {"status": self.state.value}

    async def readiness_payload(self, app: FastAPI) -> tuple[int, dict[str, Any]]:
        state = self.state
        if state != HealthState.STARTED:
            return 503, {"status": "not_ready", "reason": state.value, "checks": {}}
        results = await self._run_checks(app, self.config.readiness_checks)
        ready = all(status == "pass" for status in results.values())
        return (
            200 if ready else 503,
            {
                "status": "ready" if ready else "not_ready",
                "checks": results,
            },
        )

    async def _run_checks(
        self, app: FastAPI, checks: Sequence[HealthCheck]
    ) -> dict[str, HealthStatus]:
        if not checks:
            return {}
        outcomes = await asyncio.gather(*(self._run_check(app, check) for check in checks))
        return {check.name: outcome for check, outcome in zip(checks, outcomes, strict=True)}

    async def _run_check(self, app: FastAPI, check: HealthCheck) -> HealthStatus:
        try:
            result = await asyncio.wait_for(
                self._invoke_callback(app, check.callback), timeout=check.timeout_seconds
            )
        except TimeoutError:
            return "timeout"
        except Exception:
            return "fail"
        if isinstance(result, HealthCheckResult):
            return "pass" if result.healthy else "fail"
        return "pass" if result is True else "fail"

    async def _invoke_callback(
        self, app: FastAPI, callback: HealthCallback
    ) -> HealthCallbackResult:
        if inspect.iscoroutinefunction(callback):
            result = await callback(app)
        else:
            result = await asyncio.to_thread(callback, app)
            if inspect.isawaitable(result):
                result = await result
        return cast(HealthCallbackResult, result)
