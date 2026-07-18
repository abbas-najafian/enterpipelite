from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import Request

from enterpipelite.core.exceptions import (
    AuthProviderUnavailableError,
    SecurityConfigurationError,
)
from enterpipelite.security import (
    AuthRequirement,
    OidcAuthProvider,
    SecurityRegistry,
    configure_security,
)


class FakePyJWTError(Exception):
    pass


class FakeExceptions:
    PyJWTError = FakePyJWTError


class FakePyJWKResult:
    def __init__(self, key: str) -> None:
        self.key = key


class FakePyJWK:
    @staticmethod
    def from_dict(data: Mapping[str, Any], algorithm: str) -> FakePyJWKResult:
        return FakePyJWKResult(f"{data['kid']}:{algorithm}")


class FakeJwt:
    exceptions = FakeExceptions
    PyJWK = FakePyJWK

    def get_unverified_header(self, raw_token: str) -> Mapping[str, Any]:
        return _decode_segment(raw_token.split(".")[0])

    def decode(self, raw_token: str, **kwargs: Any) -> Mapping[str, Any]:
        header_segment, claims_segment, signature = raw_token.split(".")
        header = _decode_segment(header_segment)
        claims = _decode_segment(claims_segment)
        if header.get("alg") not in kwargs["algorithms"] or signature != str(kwargs["key"]):
            raise FakePyJWTError("invalid token")
        now = datetime.now(UTC).timestamp()
        if claims.get("exp", 0) <= now or claims.get("nbf", 0) > now:
            raise FakePyJWTError("invalid time")
        if claims.get("iss") != kwargs.get("issuer"):
            raise FakePyJWTError("wrong issuer")
        token_audience = claims.get("aud")
        token_audiences = [token_audience] if isinstance(token_audience, str) else token_audience
        if not isinstance(token_audiences, list) or not set(kwargs["audience"]).intersection(
            token_audiences
        ):
            raise FakePyJWTError("wrong audience")
        if not isinstance(claims.get("sub"), str):
            raise FakePyJWTError("invalid subject")
        return claims


def request(authorization: str | None) -> Request:
    headers = [] if authorization is None else [(b"authorization", authorization.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def token(
    *,
    key: str = "static-key",
    algorithm: str = "RS256",
    kid: str = "key-1",
    issuer: str = "https://issuer.example",
    audience: str = "api",
    claims: Mapping[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": "user-123",
        "iss": issuer,
        "aud": audience,
        "exp": (now + timedelta(minutes=5)).timestamp(),
        "nbf": (now - timedelta(minutes=1)).timestamp(),
        "scope": "orders:read orders:write",
    }
    payload.update(claims or {})
    return ".".join(
        (
            _encode_segment({"alg": algorithm, "kid": kid}),
            _encode_segment(payload),
            key,
        )
    )


def _encode_segment(value: Mapping[str, Any]) -> str:
    encoded = base64.urlsafe_b64encode(json.dumps(value).encode()).decode()
    return encoded.rstrip("=")


def _decode_segment(value: str) -> Mapping[str, Any]:
    padded = value + "=" * (-len(value) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


@pytest.mark.asyncio
async def test_oidc_discovery_and_jwks_are_cached() -> None:
    requests: list[str] = []

    def handler(http_request: httpx.Request) -> httpx.Response:
        requests.append(http_request.url.path)
        if http_request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": "https://issuer.example",
                    "jwks_uri": "https://issuer.example/jwks",
                },
            )
        return httpx.Response(
            200,
            json={"keys": [{"kid": "key-1", "kty": "RSA", "alg": "RS256", "use": "sig"}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OidcAuthProvider(
        "oidc",
        discovery_url="https://issuer.example/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        consumer_claim="tenant_id",
        client=client,
        jwt_module=FakeJwt(),
    )
    raw_token = token(key="key-1:RS256", claims={"tenant_id": "tenant-9", "scp": ["openid"]})

    first = await provider.authenticate(
        request(f"Bearer {raw_token}"), AuthRequirement(provider="oidc")
    )
    second = await provider.authenticate(
        request(f"Bearer {raw_token}"), AuthRequirement(provider="oidc")
    )

    assert first is not None and first.consumer_id == "tenant-9"
    assert first.scopes == frozenset({"orders:read", "orders:write", "openid"})
    assert second is not None
    assert requests == ["/.well-known/openid-configuration", "/jwks"]
    await client.aclose()


@pytest.mark.asyncio
async def test_oidc_unknown_kid_refreshes_jwks_once() -> None:
    jwks_requests = 0

    def handler(http_request: httpx.Request) -> httpx.Response:
        nonlocal jwks_requests
        if "openid-configuration" in http_request.url.path:
            return httpx.Response(
                200,
                json={
                    "issuer": "https://issuer.example",
                    "jwks_uri": "https://issuer.example/jwks",
                },
            )
        jwks_requests += 1
        keys = [{"kid": "key-1", "kty": "RSA", "alg": "RS256"}]
        if jwks_requests >= 2:
            keys.append({"kid": "key-2", "kty": "RSA", "alg": "RS256"})
        return httpx.Response(200, json={"keys": keys})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OidcAuthProvider(
        "oidc",
        discovery_url="https://issuer.example/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        client=client,
        jwt_module=FakeJwt(),
    )

    await provider.authenticate(
        request(f"Bearer {token(key='key-1:RS256', kid='key-1')}"), AuthRequirement(provider="oidc")
    )
    rotated = await provider.authenticate(
        request(f"Bearer {token(key='key-2:RS256', kid='key-2')}"), AuthRequirement(provider="oidc")
    )

    assert rotated is not None
    assert jwks_requests == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_oidc_rejects_wrong_issuer_audience_and_token_times() -> None:
    def handler(http_request: httpx.Request) -> httpx.Response:
        if "openid-configuration" in http_request.url.path:
            return httpx.Response(
                200,
                json={
                    "issuer": "https://issuer.example",
                    "jwks_uri": "https://issuer.example/jwks",
                },
            )
        return httpx.Response(
            200,
            json={"keys": [{"kid": "key-1", "kty": "RSA", "alg": "RS256"}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OidcAuthProvider(
        "oidc",
        discovery_url="https://issuer.example/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        client=client,
        jwt_module=FakeJwt(),
    )

    for raw_token in (
        token(key="key-1:RS256", issuer="https://wrong.example"),
        token(key="key-1:RS256", audience="wrong"),
        token(key="key-1:RS256", algorithm="HS256"),
    ):
        with pytest.raises(Exception) as invalid:
            await provider.authenticate(
                request(f"Bearer {raw_token}"), AuthRequirement(provider="oidc")
            )
        assert invalid.value.__class__.__name__ == "AuthenticationError"
    await client.aclose()


def test_oidc_openapi_does_not_fetch_network() -> None:
    calls = 0

    def handler(http_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OidcAuthProvider(
        "oidc",
        discovery_url="https://issuer.example/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        client=client,
        jwt_module=FakeJwt(),
    )

    definition = provider.openapi_definition()

    assert dict(definition.scheme) == {
        "type": "openIdConnect",
        "openIdConnectUrl": "https://issuer.example/.well-known/openid-configuration",
    }
    assert calls == 0


@pytest.mark.asyncio
async def test_oidc_network_failure_is_503() -> None:
    def handler(http_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=http_request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OidcAuthProvider(
        "oidc",
        discovery_url="https://issuer.example/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        client=client,
        jwt_module=FakeJwt(),
    )

    with pytest.raises(AuthProviderUnavailableError) as unavailable:
        await provider.authenticate(request(f"Bearer {token()}"), AuthRequirement(provider="oidc"))
    assert unavailable.value.status_code == 503
    await client.aclose()


@pytest.mark.asyncio
async def test_oidc_requires_https_except_explicit_test_override() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"issuer": "http://issuer.test", "jwks_uri": "http://issuer.test/jwks"},
            )
        )
    )
    secure = OidcAuthProvider(
        "oidc",
        discovery_url="http://issuer.test/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        client=client,
        jwt_module=FakeJwt(),
    )
    with pytest.raises(SecurityConfigurationError):
        await secure.authenticate(request(f"Bearer {token()}"), AuthRequirement(provider="oidc"))

    insecure = OidcAuthProvider(
        "oidc-test",
        discovery_url="http://issuer.test/.well-known/openid-configuration",
        audiences=["api"],
        algorithms=["RS256"],
        allow_insecure_http=True,
        client=client,
        jwt_module=FakeJwt(),
    )
    assert insecure.openapi_definition().scheme["type"] == "openIdConnect"
    await client.aclose()


def test_oidc_and_oauth2_config_factories_are_built_in() -> None:
    for provider_type in ("oidc", "oauth2"):
        registry = configure_security(
            SecurityRegistry(),
            {
                "auth_providers": {
                    provider_type: {
                        "type": provider_type,
                        "discovery_url": "https://issuer.example/.well-known/openid-configuration",
                        "audiences": ["api"],
                        "algorithms": ["RS256"],
                    }
                }
            },
            include_entry_points=False,
        )
        assert isinstance(registry.auth.get(provider_type), OidcAuthProvider)


def test_oidc_config_rejects_inline_secret() -> None:
    with pytest.raises(SecurityConfigurationError):
        configure_security(
            SecurityRegistry(),
            {
                "auth_providers": {
                    "oidc": {
                        "type": "oidc",
                        "discovery_url": "https://issuer.example/.well-known/openid-configuration",
                        "audiences": ["api"],
                        "algorithms": ["RS256"],
                        "client_secret": "must-not-be-inline",
                    }
                }
            },
            include_entry_points=False,
        )
