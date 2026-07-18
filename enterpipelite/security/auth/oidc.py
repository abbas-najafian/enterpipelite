from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any, cast

import httpx
from fastapi import Request

from enterpipelite.core.exceptions import AuthenticationError, SecurityConfigurationError
from enterpipelite.security.models import (
    AuthOpenAPIDefinition,
    AuthProviderCapabilities,
    AuthRequirement,
    Principal,
)

from ._jwt import (
    InvalidTokenError,
    JwksCache,
    bearer_token,
    decode_token,
    fetch_json,
    load_pyjwt,
    normalize_algorithms,
    normalize_claim_names,
    optional_claim_text,
    parse_scopes,
    parse_string_values,
    principal_partition,
    provider_unavailable,
    require_https,
    resolve_direct_or_env,
    resolve_string_values,
    unverified_header,
    validate_header_algorithm,
)
from .base import AuthProvider

_DEFAULT_SCOPE_CLAIMS = ("scope", "scp")


class OidcAuthProvider(AuthProvider):
    """Validate OIDC access tokens for a resource server using discovery and JWKS."""

    def __init__(
        self,
        name: str,
        *,
        discovery_url: str | None = None,
        discovery_url_env: str | None = None,
        audiences: Sequence[str] | None = None,
        audiences_env: str | None = None,
        algorithms: Sequence[str],
        scope_claims: Sequence[str] = _DEFAULT_SCOPE_CLAIMS,
        consumer_claim: str | None = None,
        scheme_name: str | None = None,
        discovery_ttl_seconds: float = 300.0,
        jwks_ttl_seconds: float = 300.0,
        request_timeout_seconds: float = 10.0,
        allow_insecure_http: bool = False,
        client: httpx.AsyncClient | None = None,
        jwt_module: Any | None = None,
    ) -> None:
        super().__init__(name)
        if discovery_ttl_seconds <= 0:
            raise ValueError("OIDC discovery cache TTL must be positive")
        if request_timeout_seconds <= 0:
            raise ValueError("OIDC request timeout must be positive")
        self.discovery_url = _optional_text(discovery_url, "discovery_url")
        self.discovery_url_env = _optional_text(discovery_url_env, "discovery_url_env")
        if (self.discovery_url is None) == (self.discovery_url_env is None):
            raise ValueError("Configure exactly one of discovery_url or discovery_url_env")
        self.audiences = tuple(audiences) if audiences is not None else ()
        self.audiences_env = _optional_text(audiences_env, "audiences_env")
        if self.audiences and self.audiences_env is not None:
            raise ValueError("Configure only one of audiences or audiences_env")
        if not self.audiences and self.audiences_env is None:
            raise ValueError("OIDC audiences or audiences_env is required")
        self.algorithms = normalize_algorithms(algorithms)
        self.scope_claims = normalize_claim_names(scope_claims)
        self.consumer_claim = _optional_text(consumer_claim, "consumer_claim")
        self.scheme_name = scheme_name or _openapi_name(name)
        self.discovery_ttl_seconds = float(discovery_ttl_seconds)
        self.request_timeout_seconds = float(request_timeout_seconds)
        self.allow_insecure_http = allow_insecure_http
        self._client = client
        self._jwt_module = jwt_module
        self._discovery_lock = asyncio.Lock()
        self._discovery: Mapping[str, Any] | None = None
        self._discovery_url_cache: str | None = None
        self._discovery_expires_at = 0.0
        self._jwks = JwksCache(
            name,
            ttl_seconds=jwks_ttl_seconds,
            client=client,
            timeout_seconds=request_timeout_seconds,
            jwt_module=jwt_module,
        )

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities(supports_challenge=True, supports_openapi=True)

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        try:
            token = bearer_token(request.headers.get("Authorization"))
            if token is None:
                return None
            jwt_module = load_pyjwt(self._jwt_module)
            header = unverified_header(jwt_module, token)
            algorithm = validate_header_algorithm(header, self.algorithms)
            discovery = await self._get_discovery()
            issuer = cast(str, discovery["issuer"])
            jwks_url = cast(str, discovery["jwks_uri"])
            kid = header.get("kid")
            if not isinstance(kid, str) or not kid.strip():
                raise InvalidTokenError("JWT key id is missing")
            key = await self._jwks.get_key(jwks_url, kid, algorithm)
            audiences = resolve_string_values(
                self.audiences or None,
                self.audiences_env,
                field="audiences",
                required=True,
            )
            claims = decode_token(
                jwt_module,
                token,
                key=key,
                algorithms=self.algorithms,
                issuer=issuer,
                audiences=audiences,
            )
            subject = str(claims["sub"])
            consumer_id = optional_claim_text(claims, self.consumer_claim)
            return Principal(
                subject=subject,
                provider=self.name,
                consumer_id=consumer_id,
                credential_id=None,
                cache_partition=principal_partition(self.name, subject, consumer_id),
                scopes=parse_scopes(claims, self.scope_claims),
                claims=claims,
            )
        except InvalidTokenError as exc:
            raise self._invalid_token() from exc

    async def close(self) -> None:
        await self._jwks.close()
        self._client = None
        await super().close()

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": "Bearer"}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        url = resolve_direct_or_env(
            self.discovery_url,
            self.discovery_url_env,
            field="discovery_url",
            required=True,
        )
        if url is None:  # pragma: no cover - required resolution guarantees a value
            raise SecurityConfigurationError("OIDC discovery URL is not configured")
        return AuthOpenAPIDefinition(
            name=self.scheme_name,
            scheme={"type": "openIdConnect", "openIdConnectUrl": url},
        )

    async def _get_discovery(self) -> Mapping[str, Any]:
        url = resolve_direct_or_env(
            self.discovery_url,
            self.discovery_url_env,
            field="discovery_url",
            required=True,
        )
        if url is None:  # pragma: no cover - required resolution guarantees a value
            raise SecurityConfigurationError("OIDC discovery URL is not configured")
        require_https(
            url,
            field="OIDC discovery URL",
            allow_insecure_http=self.allow_insecure_http,
        )
        now = time.monotonic()
        if (
            self._discovery is not None
            and self._discovery_url_cache == url
            and now < self._discovery_expires_at
        ):
            return self._discovery
        async with self._discovery_lock:
            now = time.monotonic()
            if (
                self._discovery is not None
                and self._discovery_url_cache == url
                and now < self._discovery_expires_at
            ):
                return self._discovery
            data = await fetch_json(
                url,
                provider_name=self.name,
                client=self._client,
                timeout_seconds=self.request_timeout_seconds,
            )
            issuer = data.get("issuer")
            jwks_url = data.get("jwks_uri")
            if not isinstance(issuer, str) or not issuer.strip():
                raise provider_unavailable(self.name, "OIDC discovery issuer is missing")
            if not isinstance(jwks_url, str) or not jwks_url.strip():
                raise provider_unavailable(self.name, "OIDC discovery jwks_uri is missing")
            normalized_issuer = issuer.strip()
            normalized_jwks_url = jwks_url.strip()
            try:
                require_https(
                    normalized_issuer,
                    field="OIDC issuer",
                    allow_insecure_http=self.allow_insecure_http,
                )
                require_https(
                    normalized_jwks_url,
                    field="OIDC JWKS URL",
                    allow_insecure_http=self.allow_insecure_http,
                )
            except SecurityConfigurationError as exc:
                raise provider_unavailable(self.name, "OIDC discovery metadata is invalid") from exc
            document = dict(data)
            document["issuer"] = normalized_issuer
            document["jwks_uri"] = normalized_jwks_url
            self._discovery = document
            self._discovery_url_cache = url
            self._discovery_expires_at = time.monotonic() + self.discovery_ttl_seconds
            return self._discovery

    def _invalid_token(self) -> AuthenticationError:
        return AuthenticationError(
            "Authentication credentials are missing or invalid",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )


def create_provider(
    name: str,
    config: Mapping[str, Any],
    stores: Any | None = None,
) -> OidcAuthProvider:
    del stores
    algorithms = parse_string_values(config.get("algorithms"), field="algorithms")
    if not algorithms:
        raise SecurityConfigurationError(
            "OIDC auth provider requires an explicit algorithms allowlist",
            details={"provider": name},
        )
    audiences = parse_string_values(config.get("audiences"), field="audiences")
    scope_claims = parse_string_values(
        config.get("scope_claims", _DEFAULT_SCOPE_CLAIMS), field="scope_claims"
    )
    return OidcAuthProvider(
        name,
        discovery_url=_config_text(config, "discovery_url"),
        discovery_url_env=_config_text(config, "discovery_url_env"),
        audiences=audiences,
        audiences_env=_config_text(config, "audiences_env"),
        algorithms=algorithms,
        scope_claims=scope_claims,
        consumer_claim=_config_text(config, "consumer_claim"),
        scheme_name=_config_text(config, "scheme_name", "openapi_name"),
        discovery_ttl_seconds=float(
            config.get("discovery_ttl_seconds", config.get("discovery_ttl", 300.0))
        ),
        jwks_ttl_seconds=float(config.get("jwks_ttl_seconds", config.get("jwks_ttl", 300.0))),
        request_timeout_seconds=float(
            config.get("request_timeout_seconds", config.get("timeout_seconds", 10.0))
        ),
        allow_insecure_http=_config_bool(config, "allow_insecure_http", False),
    )


def _config_text(config: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        if key in config and config[key] is not None:
            if not isinstance(config[key], str):
                raise SecurityConfigurationError(f"{key} must be a string")
            return str(config[key])
    return None


def _config_bool(config: Mapping[str, Any], key: str, default: bool) -> bool:
    value = config.get(key, default)
    if not isinstance(value, bool):
        raise SecurityConfigurationError(f"{key} must be a boolean")
    return value


def _optional_text(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be empty")
    return normalized


def _openapi_name(name: str) -> str:
    words = re.split(r"[^A-Za-z0-9]+", name)
    suffix = "".join(word[:1].upper() + word[1:] for word in words if word)
    return f"{suffix or 'EnterPipe'}Oidc"


plugin = create_provider
