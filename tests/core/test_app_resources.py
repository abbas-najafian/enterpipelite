from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from enterpipelite import EnterPipeApp, get
from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources import InMemoryCacheProvider
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.registry import ResourceRegistry


class LifecycleProvider(ResourceProvider):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.connected = 0
        self.closed = 0
        self.executed = 0
        self.validated: list[ResourceOperation] = []

    def validate_operation(self, operation: ResourceOperation) -> None:
        self.validated.append(operation)

    async def connect(self) -> None:
        self.connected += 1

    async def close(self) -> None:
        self.closed += 1
        await super().close()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        self.executed += 1
        return {"ok": True}


def test_app_does_not_connect_resources_on_startup_by_default() -> None:
    resource_registry = ResourceRegistry()
    provider = LifecycleProvider("main")
    resource_registry.register(provider)

    @get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(EnterPipeApp(resource_registry=resource_registry).build()) as client:
        assert provider.connected == 0
        assert client.get("/ping").status_code == 200
        assert provider.connected == 0

    assert provider.closed == 1


def test_first_operation_request_connects_only_used_provider() -> None:
    resource_registry = ResourceRegistry()
    used = LifecycleProvider("used")
    unused = LifecycleProvider("unused")
    resource_registry.register(used)
    resource_registry.register(unused)

    @get("/resource", operations=[{"resource": "used", "action": "read"}])
    async def resource() -> None:
        return None

    with TestClient(EnterPipeApp(resource_registry=resource_registry).build()) as client:
        response = client.get("/resource")

    assert response.status_code == 200
    assert used.connected == 1
    assert used.executed == 1
    assert unused.connected == 0


def test_eager_resources_true_connects_all_on_startup() -> None:
    resource_registry = ResourceRegistry()
    one = LifecycleProvider("one")
    two = LifecycleProvider("two")
    resource_registry.register(one)
    resource_registry.register(two)

    with TestClient(
        EnterPipeApp(resource_registry=resource_registry, eager_resources=True).build()
    ):
        assert one.connected == 1
        assert two.connected == 1


def test_eager_resources_list_connects_selected_provider() -> None:
    resource_registry = ResourceRegistry()
    one = LifecycleProvider("one")
    two = LifecycleProvider("two")
    resource_registry.register(one)
    resource_registry.register(two)

    with TestClient(
        EnterPipeApp(resource_registry=resource_registry, eager_resources=["one"]).build()
    ):
        assert one.connected == 1
        assert two.connected == 0


def test_ensure_connected_is_concurrency_safe() -> None:
    provider = LifecycleProvider("main")

    async def run() -> None:
        await asyncio.gather(*(provider.ensure_connected() for _ in range(10)))

    asyncio.run(run())

    assert provider.connected == 1
    assert provider.is_connected is True


def test_app_registers_resources_from_python_config() -> None:
    resource_registry = ResourceRegistry()

    app = EnterPipeApp(
        resource_registry=resource_registry,
        resources_config={"resources": {"default": {"type": "memory_cache"}}},
    ).build()

    assert app.title == "EnterPipeLite"
    assert isinstance(resource_registry.get("default"), InMemoryCacheProvider)


def test_app_registers_resources_from_env_json(monkeypatch) -> None:
    resource_registry = ResourceRegistry()
    monkeypatch.setenv(
        "ENTERPIPE_RESOURCES",
        json.dumps({"resources": {"default": {"type": "memory_cache"}}}),
    )

    EnterPipeApp(resource_registry=resource_registry).build()

    assert isinstance(resource_registry.get("default"), InMemoryCacheProvider)


def test_app_registers_resources_from_env_file(monkeypatch, tmp_path: Path) -> None:
    resource_registry = ResourceRegistry()
    config_path = tmp_path / "resources.json"
    config_path.write_text(
        json.dumps({"resources": {"default": {"type": "memory_cache"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("ENTERPIPE_RESOURCES_FILE", str(config_path))

    EnterPipeApp(resource_registry=resource_registry).build()

    assert isinstance(resource_registry.get("default"), InMemoryCacheProvider)


def test_build_validates_and_prewarms_provider_operations() -> None:
    resource_registry = ResourceRegistry()
    provider = LifecycleProvider("main")
    resource_registry.register(provider)

    @get(
        "/validated",
        operations=[
            {
                "resource": "main",
                "action": "read",
                "params": {"mode": "static"},
                "pass_full_body": True,
                "timeout_seconds": 2,
            }
        ],
    )
    async def validated() -> None:
        return None

    EnterPipeApp(resource_registry=resource_registry).build()

    assert provider.connected == 0
    assert provider.validated == [
        ResourceOperation(
            action="read",
            params={"mode": "static", "pass_full_body": True},
            timeout_seconds=2,
        )
    ]


def test_validate_resources_false_skips_provider_operation_validation() -> None:
    resource_registry = ResourceRegistry()
    provider = LifecycleProvider("main")
    resource_registry.register(provider)

    @get("/unvalidated", operations=[{"resource": "main", "action": "read"}])
    async def unvalidated() -> None:
        return None

    EnterPipeApp(resource_registry=resource_registry, validate_resources=False).build()

    assert provider.validated == []


def test_missing_resource_reference_fails_at_build_time() -> None:
    @get("/missing", operations=[{"resource": "missing", "action": "read"}])
    async def missing() -> None:
        return None

    try:
        EnterPipeApp(resource_registry=ResourceRegistry()).build()
    except ResourceConfigurationError as exc:
        assert exc.details["resource"] == "missing"
    else:  # pragma: no cover - assertion helper
        raise AssertionError("Expected ResourceConfigurationError")


def test_eager_startup_failure_closes_already_connected_resources() -> None:
    class FailingProvider(LifecycleProvider):
        async def connect(self) -> None:
            await super().connect()
            raise RuntimeError("boom")

    resource_registry = ResourceRegistry()
    first = LifecycleProvider("first")
    second = FailingProvider("second")
    resource_registry.register(first)
    resource_registry.register(second)

    try:
        with TestClient(
            EnterPipeApp(resource_registry=resource_registry, eager_resources=True).build()
        ):
            pass
    except RuntimeError:
        pass
    else:  # pragma: no cover - assertion helper
        raise AssertionError("Expected startup failure")

    assert first.closed == 1
