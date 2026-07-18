from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from enterpipelite.core.exceptions import AuthenticationError, SecurityConfigurationError
from enterpipelite.security import AuthRequirement
from fastapi import Request

from example_auth_provider.provider import ExampleHeaderTokenAuthProvider, create_provider


def _request(headers: Mapping[str, str] | None = None) -> Request:
    encoded_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": encoded_headers})


async def test_authenticate_returns_none_when_header_is_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_AUTH_TOKEN", "correct-token")
    provider = ExampleHeaderTokenAuthProvider("example", token_env="TEST_AUTH_TOKEN")

    assert await provider.authenticate(_request(), AuthRequirement(provider="example")) is None


async def test_authenticate_returns_principal_for_matching_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_AUTH_TOKEN", "correct-token")
    provider = ExampleHeaderTokenAuthProvider("example", token_env="TEST_AUTH_TOKEN")

    principal = await provider.authenticate(
        _request({"X-Example-Auth": "correct-token"}), AuthRequirement(provider="example")
    )

    assert principal is not None
    assert principal.subject == "example-header-token"
    assert principal.provider == "example"


async def test_authenticate_rejects_invalid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_AUTH_TOKEN", "correct-token")
    provider = ExampleHeaderTokenAuthProvider("example", token_env="TEST_AUTH_TOKEN")

    with pytest.raises(AuthenticationError):
        await provider.authenticate(
            _request({"X-Example-Auth": "incorrect-token"}), AuthRequirement(provider="example")
        )


async def test_authenticate_requires_configured_environment_token() -> None:
    provider = ExampleHeaderTokenAuthProvider("example", token_env="MISSING_TEST_AUTH_TOKEN")

    with pytest.raises(SecurityConfigurationError):
        await provider.authenticate(
            _request({"X-Example-Auth": "provided-token"}), AuthRequirement(provider="example")
        )


def test_template_declares_external_entry_point_and_wheel_package() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")

    assert '[project.entry-points."enterpipelite.auth_providers"]' in pyproject
    assert 'header_token_example = "example_auth_provider.provider:plugin"' in pyproject
    assert 'packages = ["src/example_auth_provider"]' in pyproject
    for protected_name in ("api_key", "jwt", "oidc", "oauth2"):
        assert f"{protected_name} =" not in pyproject


def test_factory_uses_named_environment_configuration() -> None:
    config: Mapping[str, Any] = {
        "token_env": "EXAMPLE_PLUGIN_TOKEN",
        "header": "X-Plugin-Token",
        "scheme_name": "ExamplePlugin",
    }

    provider = create_provider("custom-example", config)

    assert provider.name == "custom-example"
    assert provider.token_env == "EXAMPLE_PLUGIN_TOKEN"
    assert provider.header == "X-Plugin-Token"
    assert provider.openapi_definition().name == "ExamplePlugin"
