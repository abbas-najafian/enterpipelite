from __future__ import annotations

from fastapi.testclient import TestClient

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import AuthenticationError, ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.resources.sentry import SentryProvider


class FakeReporterProvider(SentryProvider):
    def __init__(self, *, fail: bool = False) -> None:
        super().__init__("error_reporting", report_exceptions=True)
        self.fail = fail
        self.captured: list[Exception] = []

    async def execute(
        self,
        operation: ResourceOperation,
        params: dict[str, object],
        context: RequestContext | None = None,
    ) -> object:
        if self.fail:
            raise RuntimeError("reporter failed")
        exception = params["exception"]
        assert isinstance(exception, Exception)
        self.captured.append(exception)
        return None


def test_enterpipe_error_is_normalized() -> None:
    @get("/boom")
    async def boom() -> None:
        raise ResourceError("service failed", details={"resource": "demo"})

    response = TestClient(EnterPipeApp().build()).get("/boom")

    assert response.status_code == 502
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "resource_error"
    assert body["error"]["details"] == {"resource": "demo"}


def test_enterpipe_error_headers_are_preserved() -> None:
    @get("/auth-error")
    async def auth_error() -> None:
        raise AuthenticationError("missing", headers={"WWW-Authenticate": "Bearer"})

    response = TestClient(EnterPipeApp().build()).get("/auth-error")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_unexpected_exception_is_reported_by_resource_provider() -> None:
    resource_registry = ResourceRegistry()
    reporter = FakeReporterProvider()
    resource_registry.register(reporter)

    @get("/unexpected")
    async def unexpected() -> None:
        raise RuntimeError("boom")

    response = TestClient(EnterPipeApp(resource_registry=resource_registry).build()).get(
        "/unexpected"
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_server_error"
    assert len(reporter.captured) == 1
    assert str(reporter.captured[0]) == "boom"


def test_unexpected_exception_reporting_failure_is_ignored() -> None:
    resource_registry = ResourceRegistry()
    resource_registry.register(FakeReporterProvider(fail=True))

    @get("/unexpected")
    async def unexpected() -> None:
        raise RuntimeError("boom")

    response = TestClient(EnterPipeApp(resource_registry=resource_registry).build()).get(
        "/unexpected"
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_server_error"
