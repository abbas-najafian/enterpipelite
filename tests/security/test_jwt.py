from __future__ import annotations

import base64
import importlib
import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import Request

from enterpipelite.core.exceptions import (
    AuthenticationError,
    AuthProviderUnavailableError,
    SecurityConfigurationError,
)
from enterpipelite.security import AuthRequirement, JwtAuthProvider
from enterpipelite.security.auth.jwt import create_provider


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

    def get_unverified_header(self, token: str) -> Mapping[str, Any]:
        return _decode_segment(token.split(".")[0])

    def decode(self, token: str, **kwargs: Any) -> Mapping[str, Any]:
        header_segment, claims_segment, signature = token.split(".")
        header = _decode_segment(header_segment)
        claims = _decode_segment(claims_segment)
        algorithm = header.get("alg")
        if algorithm not in kwargs["algorithms"]:
            raise FakePyJWTError("disallowed algorithm")
        expected_signature = str(kwargs["key"])
        if signature != expected_signature:
            raise FakePyJWTError("invalid signature")
        now = datetime.now(UTC).timestamp()
        if claims.get("exp", 0) <= now:
            raise FakePyJWTError("expired")
        if claims.get("nbf", 0) > now:
            raise FakePyJWTError("not active")
        if kwargs.get("issuer") is not None and claims.get("iss") != kwargs["issuer"]:
            raise FakePyJWTError("wrong issuer")
        audience = kwargs.get("audience")
        if audience:
            token_audience = claims.get("aud")
            token_audiences = (
                [token_audience] if isinstance(token_audience, str) else token_audience
            )
            if not isinstance(token_audiences, list) or not set(audience).intersection(
                token_audiences
            ):
                raise FakePyJWTError("wrong audience")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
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
    expires_delta: timedelta = timedelta(minutes=5),
    not_before_delta: timedelta = timedelta(minutes=-1),
    claims: Mapping[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": "user-123",
        "iss": issuer,
        "aud": audience,
        "exp": (now + expires_delta).timestamp(),
        "nbf": (now + not_before_delta).timestamp(),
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
async def test_static_jwt_validates_and_builds_stable_principal(monkeypatch) -> None:
    monkeypatch.setenv("JWT_PUBLIC_KEY", "static-key")
    provider = JwtAuthProvider(
        "access-token",
        algorithms=["RS256"],
        verification_key_env="JWT_PUBLIC_KEY",
        issuer="https://issuer.example",
        audiences=["api"],
        consumer_claim="tenant_id",
        jwt_module=FakeJwt(),
    )

    principal = await provider.authenticate(
        request(f"Bearer {token(claims={'tenant_id': 'tenant-7', 'scp': ['profile']})}"),
        AuthRequirement(provider="access-token"),
    )

    assert principal is not None
    assert principal.subject == "user-123"
    assert principal.consumer_id == "tenant-7"
    assert principal.credential_id is None
    assert principal.scopes == frozenset({"orders:read", "orders:write", "profile"})
    assert principal.cache_partition is not None
    assert "tenant-7" not in principal.cache_partition
    assert "static-key" not in principal.cache_partition


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw_token",
    [
        token(key="wrong-key"),
        token(issuer="https://other.example"),
        token(audience="other"),
        token(expires_delta=timedelta(minutes=-1)),
        token(not_before_delta=timedelta(minutes=5)),
        token(algorithm="HS256"),
    ],
)
async def test_static_jwt_rejects_invalid_tokens(monkeypatch, raw_token: str) -> None:
    monkeypatch.setenv("JWT_PUBLIC_KEY", "static-key")
    provider = JwtAuthProvider(
        "jwt",
        algorithms=["RS256"],
        verification_key_env="JWT_PUBLIC_KEY",
        issuer="https://issuer.example",
        audiences=["api"],
        jwt_module=FakeJwt(),
    )

    with pytest.raises(AuthenticationError) as invalid:
        await provider.authenticate(request(f"Bearer {raw_token}"), AuthRequirement(provider="jwt"))

    assert invalid.value.headers == {"WWW-Authenticate": 'Bearer error="invalid_token"'}


@pytest.mark.asyncio
async def test_missing_and_malformed_bearer_credentials(monkeypatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "static-key")
    provider = JwtAuthProvider(
        "jwt", algorithms=["HS256"], secret_env="JWT_SECRET", jwt_module=FakeJwt()
    )

    assert await provider.authenticate(request(None), AuthRequirement(provider="jwt")) is None
    basic = await provider.authenticate(request("Basic abc"), AuthRequirement(provider="jwt"))
    assert basic is None
    with pytest.raises(AuthenticationError):
        await provider.authenticate(request("Bearer"), AuthRequirement(provider="jwt"))
    with pytest.raises(AuthenticationError):
        await provider.authenticate(request("Bearer one two"), AuthRequirement(provider="jwt"))


@pytest.mark.asyncio
async def test_missing_pyjwt_is_lazy_and_ordinary_import_works(monkeypatch) -> None:
    provider = JwtAuthProvider("jwt", algorithms=["HS256"], secret_env="JWT_SECRET")
    original_import = importlib.import_module

    def missing(name: str, package: str | None = None) -> Any:
        if name == "jwt":
            raise ImportError("missing")
        return original_import(name, package)

    monkeypatch.setattr(importlib, "import_module", missing)
    sys.modules.pop("jwt", None)

    assert provider.openapi_definition().scheme["bearerFormat"] == "JWT"
    with pytest.raises(SecurityConfigurationError):
        await provider.authenticate(request(f"Bearer {token()}"), AuthRequirement(provider="jwt"))


@pytest.mark.asyncio
async def test_jwks_cache_and_unknown_kid_refresh() -> None:
    requests = 0

    def handler(http_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        keys = [{"kid": "key-1", "kty": "RSA", "alg": "RS256", "use": "sig"}]
        if requests >= 2:
            keys.append({"kid": "key-2", "kty": "RSA", "alg": "RS256", "use": "sig"})
        return httpx.Response(200, json={"keys": keys})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = JwtAuthProvider(
        "jwt",
        algorithms=["RS256"],
        jwks_url="https://issuer.example/jwks",
        issuer="https://issuer.example",
        audiences=["api"],
        client=client,
        jwt_module=FakeJwt(),
    )

    first = token(key="key-1:RS256", kid="key-1")
    rotated = token(key="key-2:RS256", kid="key-2")
    assert (
        await provider.authenticate(request(f"Bearer {first}"), AuthRequirement(provider="jwt"))
        is not None
    )
    assert (
        await provider.authenticate(request(f"Bearer {first}"), AuthRequirement(provider="jwt"))
        is not None
    )
    assert requests == 1
    assert (
        await provider.authenticate(request(f"Bearer {rotated}"), AuthRequirement(provider="jwt"))
        is not None
    )
    assert requests == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_jwks_network_failure_is_provider_unavailable() -> None:
    def handler(http_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=http_request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = JwtAuthProvider(
        "jwt",
        algorithms=["RS256"],
        jwks_url="https://issuer.example/jwks",
        client=client,
        jwt_module=FakeJwt(),
    )

    with pytest.raises(AuthProviderUnavailableError) as unavailable:
        await provider.authenticate(request(f"Bearer {token()}"), AuthRequirement(provider="jwt"))
    assert unavailable.value.status_code == 503
    await client.aclose()


def test_jwt_config_factory_requires_env_secret_and_explicit_algorithms(monkeypatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "secret")
    provider = create_provider(
        "jwt",
        {"algorithms": ["HS256"], "secret_env": "JWT_SECRET", "audiences": ["api"]},
    )
    assert isinstance(provider, JwtAuthProvider)
    with pytest.raises(SecurityConfigurationError):
        create_provider("jwt", {"secret_env": "JWT_SECRET"})
