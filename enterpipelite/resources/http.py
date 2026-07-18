from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

import httpx

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.core.injector_utils import resolve_parameter_mapping

from .base import ResourceOperation, ResourceProvider


class HttpServiceProvider(ResourceProvider):
    """Outbound HTTP provider with environment-backed API-key support."""

    def __init__(
        self,
        name: str,
        *,
        base_url: str | None = None,
        base_url_env: str | None = None,
        timeout_seconds: float = 10.0,
        headers: Mapping[str, str] | None = None,
        api_key_env: str | None = None,
        api_key_header: str = "X-API-Key",
        api_key_prefix: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(name)
        self.base_url = base_url
        self.base_url_env = base_url_env
        self.timeout_seconds = timeout_seconds
        self.headers = dict(headers or {})
        self.api_key_env = api_key_env
        self.api_key_header = api_key_header
        self.api_key_prefix = api_key_prefix
        self._client = client
        self._owns_client = client is None

    async def connect(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._resolved_base_url(),
                timeout=self.timeout_seconds,
            )

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
        self._client = None
        self.mark_disconnected()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> dict[str, Any]:
        await self.ensure_connected()
        if self._client is None:
            raise ResourceConfigurationError("HTTP client is not configured")

        method = str(operation.params.get("method", operation.action)).upper()
        path = str(operation.params.get("path", ""))
        headers = self._headers(operation.params.get("headers"), params)
        query = self._mapped_value(operation.params.get("query"), params)
        json_body = self._json_body(operation, params, context)

        try:
            response = await self._client.request(
                method,
                path,
                params=query,
                json=json_body,
                headers=headers,
                timeout=operation.timeout_seconds or self.timeout_seconds,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ResourceError(
                "Outbound HTTP call failed", details={"resource": self.name}
            ) from exc

        try:
            data: Any = response.json()
        except ValueError:
            data = response.text
        return {
            "status_code": response.status_code,
            "data": data,
            "headers": dict(response.headers),
        }

    def _resolved_base_url(self) -> str:
        if self.base_url:
            return self.base_url
        if self.base_url_env:
            value = os.getenv(self.base_url_env)
            if value:
                return value
        raise ResourceConfigurationError(
            "HTTP service base URL is not configured",
            details={"resource": self.name, "base_url_env": self.base_url_env},
        )

    def _headers(self, extra: Any, params: Mapping[str, Any]) -> dict[str, str]:
        headers = dict(self.headers)
        mapped_extra = self._mapped_value(extra, params)
        if isinstance(mapped_extra, Mapping):
            headers.update({str(key): str(value) for key, value in mapped_extra.items()})
        if self.api_key_env:
            api_key = os.getenv(self.api_key_env)
            if api_key:
                headers[self.api_key_header] = f"{self.api_key_prefix}{api_key}"
        return headers

    def _json_body(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None,
    ) -> Any:
        if operation.params.get("pass_full_body"):
            if context is not None:
                return context.state.get("body", params.get("body", params))
            return params.get("body", params)
        body_template = operation.params.get("json")
        if body_template is None:
            return params if str(operation.action).upper() in {"POST", "PUT", "PATCH"} else None
        return self._mapped_value(body_template, params)

    def _mapped_value(self, template: Any, params: Mapping[str, Any]) -> Any:
        if isinstance(template, Mapping):
            return resolve_parameter_mapping(template, params)
        return template


def create_provider(name: str, config: Mapping[str, Any]) -> HttpServiceProvider:
    configured_headers = config.get("headers")
    if isinstance(configured_headers, Mapping):
        protected_headers = {
            str(header).strip().lower()
            for header in configured_headers
            if str(header).strip().lower() in {"authorization", "proxy-authorization", "x-api-key"}
        }
        if protected_headers:
            raise ResourceConfigurationError(
                "Sensitive HTTP headers must be configured through api_key_env",
                details={"resource": name, "headers": sorted(protected_headers)},
            )
    return HttpServiceProvider(
        name,
        base_url=config.get("base_url"),
        base_url_env=config.get("base_url_env"),
        timeout_seconds=float(config.get("timeout_seconds", config.get("timeout", 10.0))),
        headers=config.get("headers"),
        api_key_env=config.get("api_key_env"),
        api_key_header=str(config.get("api_key_header", "X-API-Key")),
        api_key_prefix=str(config.get("api_key_prefix", "")),
    )


plugin = create_provider
