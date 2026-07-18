from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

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
    load_pyjwt,
    normalize_algorithms,
    normalize_claim_names,
    optional_claim_text,
    parse_scopes,
    parse_string_values,
    principal_partition,
    resolve_direct_or_env,
    resolve_env_text,
    resolve_string_values,
    unverified_header,
    validate_header_algorithm,
)
from .base import AuthProvider

_DEFAULT_SCOPE_CLAIMS = ("scope", "scp")


class JwtAuthProvider(AuthProvider):
    """Validate self-contained bearer JWTs using static keys or a cached JWKS."""

    def __init__(
        self,
        name: str,
        *,
        algorithms: Sequence[str],
        verification_key_env: str | None = None,
        secret_env: str | None = None,
        issuer: str | None = None,
        issuer_env: str | None = None,
        audiences: Sequence[str] | None = None,
        audiences_env: str | None = None,
        jwks_url: str | None = None,
        jwks_url_env: str | None = None,
        scope_claims: Sequence[str] = _DEFAULT_SCOPE_CLAIMS,
        consumer_claim: str | None = None,
        scheme_name: str | None = None,
        jwks_ttl_seconds: float = 300.0,
        request_timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
        jwt_module: Any | None = None,
    ) -> None:
        super().__init__(name)
        self.algorithms = normalize_algorithms(algorithms)
        self.verification_key_env = _optional_name(verification_key_env, "verification_key_env")
        self.secret_env = _optional_name(secret_env, "secret_env")
        self.issuer = _optional_text(issuer, "issuer")
        self.issuer_env = _optional_name(issuer_env, "issuer_env")
        self.audiences = tuple(audiences) if audiences is not None else ()
        self.audiences_env = _optional_name(audiences_env, "audiences_env")
        self.jwks_url = _optional_text(jwks_url, "jwks_url")
        self.jwks_url_env = _optional_name(jwks_url_env, "jwks_url_env")
        self.scope_claims = normalize_claim_names(scope_claims)
        self.consumer_claim = _optional_text(consumer_claim, "consumer_claim")
        self.scheme_name = scheme_name or _openapi_name(name)
        self._jwt_module = jwt_module

        if self.issuer is not None and self.issuer_env is not None:
            raise ValueError("Configure only one of issuer or issuer_env")
        if self.audiences and self.audiences_env is not None:
            raise ValueError("Configure only one of audiences or audiences_env")
        if self.jwks_url is not None and self.jwks_url_env is not None:
            raise ValueError("Configure only one of jwks_url or jwks_url_env")

        static_sources = sum(
            source is not None for source in (self.verification_key_env, self.secret_env)
        )
        jwks_configured = self.jwks_url is not None or self.jwks_url_env is not None
        if static_sources + int(jwks_configured) != 1:
            raise ValueError(
                "Configure exactly one JWT key source: verification_key_env, secret_env, or JWKS"
            )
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
            key = await self._verification_key(header, algorithm)
            issuer = resolve_direct_or_env(self.issuer, self.issuer_env, field="issuer")
            audiences = resolve_string_values(
                self.audiences or None,
                self.audiences_env,
                field="audiences",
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
        await super().close()

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": "Bearer"}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return AuthOpenAPIDefinition(
            name=self.scheme_name,
            scheme={"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
        )

    async def _verification_key(self, header: Mapping[str, Any], algorithm: str) -> Any:
        if self.verification_key_env is not None:
            return resolve_env_text(
                self.verification_key_env,
                field="verification_key",
                required=True,
            )
        if self.secret_env is not None:
            return resolve_env_text(self.secret_env, field="secret", required=True)
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid.strip():
            raise InvalidTokenError("JWT key id is missing")
        url = resolve_direct_or_env(
            self.jwks_url,
            self.jwks_url_env,
            field="jwks_url",
            required=True,
        )
        if url is None:  # pragma: no cover - guarded by constructor and required resolution
            raise SecurityConfigurationError("JWT JWKS URL is not configured")
        return await self._jwks.get_key(url, kid, algorithm)

    def _invalid_token(self) -> AuthenticationError:
        return AuthenticationError(
            "Authentication credentials are missing or invalid",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )


def create_provider(
    name: str,
    config: Mapping[str, Any],
    stores: Any | None = None,
) -> JwtAuthProvider:
    del stores
    algorithms = parse_string_values(config.get("algorithms"), field="algorithms")
    if not algorithms:
        raise SecurityConfigurationError(
            "JWT auth provider requires an explicit algorithms allowlist",
            details={"provider": name},
        )
    audiences = parse_string_values(config.get("audiences"), field="audiences")
    scope_claims = parse_string_values(
        config.get("scope_claims", _DEFAULT_SCOPE_CLAIMS), field="scope_claims"
    )
    return JwtAuthProvider(
        name,
        algorithms=algorithms,
        verification_key_env=_config_text(config, "verification_key_env"),
        secret_env=_config_text(config, "secret_env"),
        issuer=_config_text(config, "issuer"),
        issuer_env=_config_text(config, "issuer_env"),
        audiences=audiences,
        audiences_env=_config_text(config, "audiences_env"),
        jwks_url=_config_text(config, "jwks_url"),
        jwks_url_env=_config_text(config, "jwks_url_env"),
        scope_claims=scope_claims,
        consumer_claim=_config_text(config, "consumer_claim"),
        scheme_name=_config_text(config, "scheme_name", "openapi_name"),
        jwks_ttl_seconds=float(config.get("jwks_ttl_seconds", config.get("jwks_ttl", 300.0))),
        request_timeout_seconds=float(
            config.get("request_timeout_seconds", config.get("timeout_seconds", 10.0))
        ),
    )


def _config_text(config: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        if key in config and config[key] is not None:
            if not isinstance(config[key], str):
                raise SecurityConfigurationError(f"{key} must be a string")
            return str(config[key])
    return None


def _optional_text(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be empty")
    return normalized


def _optional_name(value: str | None, field: str) -> str | None:
    return _optional_text(value, field)


def _openapi_name(name: str) -> str:
    words = re.split(r"[^A-Za-z0-9]+", name)
    suffix = "".join(word[:1].upper() + word[1:] for word in words if word)
    return f"{suffix or 'EnterPipe'}Jwt"


plugin = create_provider
