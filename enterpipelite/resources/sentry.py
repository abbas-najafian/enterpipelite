from __future__ import annotations

import importlib
import os
from collections.abc import Mapping
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError

from .base import ResourceOperation, ResourceProvider


class SentryProvider(ResourceProvider):
    """ResourceProvider adapter for optional Sentry exception reporting."""

    def __init__(
        self,
        name: str,
        *,
        dsn: str | None = None,
        dsn_env: str | None = None,
        report_exceptions: bool = False,
    ) -> None:
        super().__init__(name)
        self.dsn = dsn
        self.dsn_env = dsn_env
        self.report_exceptions = report_exceptions
        self._sentry_sdk: Any | None = None

    async def connect(self) -> None:
        try:
            sentry_sdk = importlib.import_module("sentry_sdk")
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            msg = "Install enterpipelite[sentry] to use SentryProvider"
            raise RuntimeError(msg) from exc

        dsn = self._dsn()
        if dsn:
            sentry_sdk.init(dsn=dsn)
        self._sentry_sdk = sentry_sdk

    async def close(self) -> None:
        self._sentry_sdk = None
        await super().close()

    def capture_exception(self, exc: Exception) -> None:
        if self._sentry_sdk is None:
            raise ResourceConfigurationError(
                "Sentry provider is not connected",
                details={"resource": self.name},
            )
        self._sentry_sdk.capture_exception(exc)

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        action = operation.action.lower()
        if action != "capture_exception":
            raise ResourceConfigurationError(
                "Unsupported Sentry operation",
                details={"resource": self.name, "action": operation.action},
            )
        await self.ensure_connected()
        exception = params.get("exception")
        if not isinstance(exception, Exception):
            raise ResourceConfigurationError(
                "Sentry capture_exception requires an exception parameter",
                details={"resource": self.name},
            )
        self.capture_exception(exception)
        return None

    def _dsn(self) -> str | None:
        if self.dsn is not None:
            return self.dsn
        if self.dsn_env:
            return os.getenv(self.dsn_env)
        return None


def create_provider(name: str, config: Mapping[str, Any]) -> SentryProvider:
    if config.get("dsn") is not None:
        raise ResourceConfigurationError(
            "Sentry DSN must be referenced through dsn_env",
            details={"resource": name, "field": "dsn"},
        )
    return SentryProvider(
        name,
        dsn_env=None if config.get("dsn_env") is None else str(config["dsn_env"]),
        report_exceptions=bool(config.get("report_exceptions", False)),
    )


plugin = create_provider
