from __future__ import annotations

import sys

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources import SentryProvider, configure_resources
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.resources.sentry import create_provider


class FakeSentrySdk:
    def __init__(self) -> None:
        self.init_calls: list[dict[str, str | None]] = []
        self.captured: list[Exception] = []

    def init(self, *, dsn: str | None = None) -> None:
        self.init_calls.append({"dsn": dsn})

    def capture_exception(self, exc: Exception) -> None:
        self.captured.append(exc)


@pytest.fixture
def fake_sentry_sdk(monkeypatch) -> FakeSentrySdk:
    fake = FakeSentrySdk()
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake)
    return fake


@pytest.mark.asyncio
async def test_sentry_provider_initializes_lazily_from_env(monkeypatch, fake_sentry_sdk) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://dsn.example/1")
    provider = SentryProvider("sentry", dsn_env="SENTRY_DSN")

    assert fake_sentry_sdk.init_calls == []

    await provider.ensure_connected()

    assert fake_sentry_sdk.init_calls == [{"dsn": "https://dsn.example/1"}]


@pytest.mark.asyncio
async def test_sentry_provider_captures_exception(fake_sentry_sdk) -> None:
    provider = SentryProvider("sentry", dsn="https://dsn.example/1")
    exc = RuntimeError("boom")

    await provider.execute(ResourceOperation("capture_exception"), {"exception": exc})

    assert fake_sentry_sdk.captured == [exc]


def test_sentry_config_rejects_literal_dsn() -> None:
    with pytest.raises(ResourceConfigurationError) as invalid:
        create_provider("sentry", {"dsn": "https://dsn.example/1"})

    assert invalid.value.details == {"resource": "sentry", "field": "dsn"}


def test_configure_resources_registers_sentry_provider() -> None:
    registry = ResourceRegistry()

    configure_resources(
        registry,
        {"resources": {"error_reporting": {"type": "sentry", "dsn_env": "SENTRY_DSN"}}},
        include_entry_points=False,
    )

    assert isinstance(registry.get("error_reporting"), SentryProvider)
