from __future__ import annotations

import asyncio
import signal
import time
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from enterpipelite import (
    EnterPipeApp,
    HealthCheck,
    HealthCheckResult,
    HealthConfig,
    HealthConfigurationError,
    get,
)
from enterpipelite.core.health import HealthState
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry


def _app(*, health: bool | HealthConfig = False, registry: EndpointRegistry | None = None):
    return EnterPipeApp(
        health=health,
        registry=registry or EndpointRegistry(),
        resource_registry=ResourceRegistry(),
        security_registry=SecurityRegistry(),
        auto_configure_resources=False,
        auto_configure_security=False,
    ).build()


def test_health_routes_are_opt_in() -> None:
    client = TestClient(_app())

    assert client.get("/health/live").status_code == 404


def test_health_routes_report_lifecycle_and_stay_out_of_openapi() -> None:
    app = _app(health=True)
    with TestClient(app) as client:
        live = client.get("/health/live")
        startup = client.get("/health/startup")
        ready = client.get("/health/ready")
        schema = client.get("/openapi.json").json()

        assert live.status_code == 200 and live.json() == {"status": "alive"}
        assert startup.status_code == 200 and startup.json() == {"status": "started"}
        assert ready.status_code == 200 and ready.json() == {"status": "ready", "checks": {}}
        assert live.headers["cache-control"] == "no-store"
        assert not {"/health/live", "/health/startup", "/health/ready"}.intersection(
            schema["paths"]
        )
        assert app.state.enterpipe_health.state == HealthState.STARTED
    assert app.state.enterpipe_health.state == HealthState.STOPPED


def test_readiness_callbacks_support_sync_async_results_and_redact_failures() -> None:
    def sync_check(app: FastAPI) -> bool:
        return app.title == "EnterPipeLite"

    async def async_check(app: FastAPI) -> HealthCheckResult:
        await asyncio.sleep(0)
        return HealthCheckResult.pass_()

    async def failing_check(app: FastAPI) -> bool:
        raise RuntimeError("secret-dsn-value")

    config = HealthConfig(
        readiness_checks=(
            HealthCheck("sync", sync_check),
            HealthCheck("async", async_check),
            HealthCheck("failing", failing_check),
        )
    )
    with TestClient(_app(health=config)) as client:
        ready = client.get("/health/ready")

    assert ready.status_code == 503
    assert ready.json() == {
        "status": "not_ready",
        "checks": {"sync": "pass", "async": "pass", "failing": "fail"},
    }
    assert "secret-dsn-value" not in ready.text
    assert client.get("/health/live").status_code == 200


def test_readiness_timeout_and_concurrent_execution() -> None:
    async def slow(app: FastAPI) -> bool:
        await asyncio.sleep(0.15)
        return True

    config = HealthConfig(
        readiness_checks=(
            HealthCheck("one", slow, timeout_seconds=0.05),
            HealthCheck("two", slow, timeout_seconds=0.05),
        )
    )
    with TestClient(_app(health=config)) as client:
        started = time.monotonic()
        ready = client.get("/health/ready")
        elapsed = time.monotonic() - started

    assert ready.status_code == 503
    assert ready.json()["checks"] == {"one": "timeout", "two": "timeout"}
    assert elapsed < 0.14


def test_draining_is_idempotent_and_skips_callbacks() -> None:
    calls = 0

    def check(app: FastAPI) -> bool:
        nonlocal calls
        calls += 1
        return True

    app = _app(health=HealthConfig(readiness_checks=(HealthCheck("dependency", check),)))
    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        controller = app.state.enterpipe_health
        controller.begin_draining()
        controller.begin_draining()
        draining = client.get("/health/ready")

    assert calls == 1
    assert draining.status_code == 503
    assert draining.json() == {"status": "not_ready", "reason": "draining", "checks": {}}


def test_health_path_collision_fails_build() -> None:
    registry = EndpointRegistry()

    @get("/health/live", registry=registry)
    async def conflicting() -> None:
        return None

    with pytest.raises(HealthConfigurationError) as collision:
        _app(health=True, registry=registry)

    assert collision.value.details == {"path": "/health/live"}


def test_user_lifespan_observes_started_then_draining() -> None:
    states: list[HealthState] = []

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        states.append(app.state.enterpipe_health.state)

    built = EnterPipeApp(
        health=True,
        registry=EndpointRegistry(),
        resource_registry=ResourceRegistry(),
        security_registry=SecurityRegistry(),
        auto_configure_resources=False,
        auto_configure_security=False,
        lifespan=lifespan,
    ).build()
    with TestClient(built) as client:
        states.append(built.state.enterpipe_health.state)
        assert client.get("/health/ready").status_code == 200

    assert states == [HealthState.STARTED, HealthState.DRAINING]


def test_health_does_not_install_signal_handlers(monkeypatch) -> None:
    calls: list[tuple[object, object]] = []

    def capture(sig, handler):  # type: ignore[no-untyped-def]
        calls.append((sig, handler))

    monkeypatch.setattr(signal, "signal", capture)
    _app(health=True)

    assert calls == []
