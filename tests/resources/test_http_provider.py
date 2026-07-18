from __future__ import annotations

import httpx
import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.http import HttpServiceProvider, create_provider


def test_http_config_rejects_literal_sensitive_headers() -> None:
    with pytest.raises(ResourceConfigurationError) as invalid:
        create_provider(
            "remote",
            {
                "base_url": "https://example.test",
                "headers": {"Authorization": "Bearer literal"},
            },
        )

    assert invalid.value.details == {"resource": "remote", "headers": ["authorization"]}


@pytest.mark.asyncio
async def test_http_provider_posts_json_with_api_key(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["api_key"] = request.headers.get("X-API-Key")
        captured["json"] = request.content.decode()
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setenv("REMOTE_KEY", "abc")
    provider = HttpServiceProvider(
        "remote",
        base_url="https://example.test",
        api_key_env="REMOTE_KEY",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://example.test",
        ),
    )

    result = await provider.execute(
        ResourceOperation(action="POST", params={"path": "/orders"}),
        {"order_id": 1},
    )

    assert result["data"] == {"ok": True}
    assert captured["method"] == "POST"
    assert captured["path"] == "/orders"
    assert captured["api_key"] == "abc"


@pytest.mark.asyncio
async def test_http_provider_supports_bearer_prefix_and_query_mapping(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("Authorization")
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setenv("CRM_TOKEN", "token-1")
    provider = HttpServiceProvider(
        "crm",
        base_url="https://crm.example.test",
        api_key_env="CRM_TOKEN",
        api_key_header="Authorization",
        api_key_prefix="Bearer ",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://crm.example.test",
        ),
    )

    await provider.execute(
        ResourceOperation(
            action="GET",
            params={"path": "/customers", "query": {"id": "customer_id"}},
        ),
        {"customer_id": 42},
    )

    assert captured["authorization"] == "Bearer token-1"
    assert captured["url"] == "https://crm.example.test/customers?id=42"


@pytest.mark.asyncio
async def test_http_provider_forwards_full_body_from_operation_context() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = request.content.decode()
        return httpx.Response(200, json={"ok": True})

    provider = HttpServiceProvider(
        "remote",
        base_url="https://example.test",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://example.test",
        ),
    )

    await provider.execute(
        ResourceOperation(action="POST", params={"path": "/forward", "pass_full_body": True}),
        {"body": {"name": "Book"}},
    )

    assert captured["json"] == '{"name":"Book"}'


@pytest.mark.asyncio
async def test_http_provider_wraps_http_errors() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "bad"})

    provider = HttpServiceProvider(
        "remote",
        base_url="https://example.test",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://example.test",
        ),
    )

    with pytest.raises(Exception, match="Outbound HTTP call failed"):
        await provider.execute(ResourceOperation(action="GET", params={"path": "/fail"}), {})
