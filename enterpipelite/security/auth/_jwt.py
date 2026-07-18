from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from typing import Any, cast
from urllib.parse import urlparse

import httpx

from enterpipelite.core.exceptions import (
    AuthProviderUnavailableError,
    SecurityConfigurationError,
)


class InvalidTokenError(Exception):
    """Internal marker for credentials that must produce an invalid-token challenge."""


class JwksCache:
    """Concurrency-safe, URL-aware JWKS cache with controlled key rotation refresh."""

    def __init__(
        self,
        provider_name: str,
        *,
        ttl_seconds: float,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
        jwt_module: Any | None = None,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("JWKS cache TTL must be positive")
        if timeout_seconds <= 0:
            raise ValueError("JWKS request timeout must be positive")
        self.provider_name = provider_name
        self.ttl_seconds = float(ttl_seconds)
        self.timeout_seconds = float(timeout_seconds)
        self._client = client
        self._owns_client = client is None
        self._jwt_module = jwt_module
        self._lock = asyncio.Lock()
        self._url: str | None = None
        self._keys: tuple[Mapping[str, Any], ...] = ()
        self._expires_at = 0.0

    async def get_key(self, url: str, kid: str, algorithm: str) -> Any:
        keys, fetched = await self._get_keys(url)
        selected = _select_jwk(keys, kid, algorithm)
        if selected is None and not fetched:
            keys = await self._refresh(url)
            selected = _select_jwk(keys, kid, algorithm)
        if selected is None:
            raise InvalidTokenError("JWT signing key is not available")
        return _jwk_key(self._jwt_module, selected, algorithm, self.provider_name)

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
        self._client = None

    async def _get_keys(self, url: str) -> tuple[tuple[Mapping[str, Any], ...], bool]:
        now = time.monotonic()
        if self._url == url and self._keys and now < self._expires_at:
            return self._keys, False
        async with self._lock:
            now = time.monotonic()
            if self._url == url and self._keys and now < self._expires_at:
                return self._keys, False
            return await self._fetch_locked(url), True

    async def _refresh(self, url: str) -> tuple[Mapping[str, Any], ...]:
        async with self._lock:
            return await self._fetch_locked(url)

    async def _fetch_locked(self, url: str) -> tuple[Mapping[str, Any], ...]:
        data = await fetch_json(
            url,
            provider_name=self.provider_name,
            client=self._client,
            timeout_seconds=self.timeout_seconds,
        )
        raw_keys = data.get("keys")
        if not isinstance(raw_keys, list) or not raw_keys:
            raise provider_unavailable(self.provider_name, "JWKS document does not contain keys")
        keys: list[Mapping[str, Any]] = []
        for raw_key in raw_keys:
            if not isinstance(raw_key, Mapping):
                raise provider_unavailable(
                    self.provider_name, "JWKS document contains an invalid key"
                )
            keys.append(cast(Mapping[str, Any], raw_key))
        self._url = url
        self._keys = tuple(keys)
        self._expires_at = time.monotonic() + self.ttl_seconds
        return self._keys


async def fetch_json(
    url: str,
    *,
    provider_name: str,
    client: httpx.AsyncClient | None,
    timeout_seconds: float,
) -> Mapping[str, Any]:
    owned_client: httpx.AsyncClient | None = None
    active_client = client
    if active_client is None:
        owned_client = httpx.AsyncClient()
        active_client = owned_client
    try:
        response = await active_client.get(url, timeout=timeout_seconds)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise provider_unavailable(provider_name, "Authentication metadata request failed") from exc
    finally:
        if owned_client is not None:
            await owned_client.aclose()
    if not isinstance(data, Mapping):
        raise provider_unavailable(provider_name, "Authentication metadata is not a JSON object")
    return cast(Mapping[str, Any], data)


def load_pyjwt(injected: Any | None = None) -> Any:
    if injected is not None:
        return injected
    try:
        return importlib.import_module("jwt")
    except ImportError as exc:
        raise SecurityConfigurationError(
            "JWT authentication requires the optional PyJWT dependency",
            details={"install": "enterpipelite[jwt]"},
        ) from exc


def unverified_header(jwt_module: Any, token: str) -> Mapping[str, Any]:
    try:
        header = jwt_module.get_unverified_header(token)
    except Exception as exc:
        if _is_pyjwt_error(jwt_module, exc):
            raise InvalidTokenError("JWT header is invalid") from exc
        raise
    if not isinstance(header, Mapping):
        raise InvalidTokenError("JWT header is invalid")
    return cast(Mapping[str, Any], header)


def validate_header_algorithm(header: Mapping[str, Any], algorithms: tuple[str, ...]) -> str:
    algorithm = header.get("alg")
    if not isinstance(algorithm, str) or algorithm not in algorithms:
        raise InvalidTokenError("JWT algorithm is not allowed")
    return algorithm


def decode_token(
    jwt_module: Any,
    token: str,
    *,
    key: Any,
    algorithms: tuple[str, ...],
    issuer: str | None,
    audiences: tuple[str, ...],
) -> Mapping[str, Any]:
    options = {
        "require": ["exp", "sub"],
        "verify_signature": True,
        "verify_exp": True,
        "verify_nbf": True,
        "verify_iss": issuer is not None,
        "verify_aud": bool(audiences),
        "verify_sub": True,
    }
    kwargs: dict[str, Any] = {
        "key": key,
        "algorithms": list(algorithms),
        "options": options,
    }
    if issuer is not None:
        kwargs["issuer"] = issuer
    if audiences:
        kwargs["audience"] = list(audiences)
    try:
        claims = jwt_module.decode(token, **kwargs)
    except Exception as exc:
        if _is_pyjwt_error(jwt_module, exc):
            raise InvalidTokenError("JWT validation failed") from exc
        raise
    if not isinstance(claims, Mapping):
        raise InvalidTokenError("JWT claims are invalid")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise InvalidTokenError("JWT subject is invalid")
    return cast(Mapping[str, Any], claims)


def bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, separator, credentials = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return None
    if not separator or not credentials or credentials != credentials.strip():
        raise InvalidTokenError("Bearer credentials are malformed")
    if any(character.isspace() for character in credentials):
        raise InvalidTokenError("Bearer credentials are malformed")
    return credentials


def parse_scopes(claims: Mapping[str, Any], claim_names: tuple[str, ...]) -> frozenset[str]:
    scopes: set[str] = set()
    for claim_name in claim_names:
        if claim_name not in claims:
            continue
        value = claims[claim_name]
        if isinstance(value, str):
            scopes.update(item for item in value.split() if item)
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            for item in value:
                if not isinstance(item, str) or not item.strip() or item != item.strip():
                    raise InvalidTokenError("JWT scope claim is invalid")
                scopes.add(item)
        else:
            raise InvalidTokenError("JWT scope claim is invalid")
    return frozenset(scopes)


def principal_partition(provider_name: str, subject: str, consumer_id: str | None) -> str:
    partition_value = consumer_id or subject
    digest = hashlib.sha256(partition_value.encode("utf-8")).hexdigest()
    return f"jwt:{provider_name}:{digest}"


def optional_claim_text(claims: Mapping[str, Any], claim_name: str | None) -> str | None:
    if claim_name is None or claim_name not in claims:
        return None
    value = claims[claim_name]
    if not isinstance(value, str) or not value.strip():
        raise InvalidTokenError("JWT consumer claim is invalid")
    return value.strip()


def normalize_algorithms(values: Sequence[str]) -> tuple[str, ...]:
    algorithms = tuple(dict.fromkeys(value.strip() for value in values if value.strip()))
    if not algorithms:
        raise ValueError("JWT algorithms allowlist cannot be empty")
    if "none" in {algorithm.lower() for algorithm in algorithms}:
        raise ValueError("The unsecured JWT algorithm is not allowed")
    return algorithms


def normalize_claim_names(values: Sequence[str]) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(value.strip() for value in values if value.strip()))
    if not names:
        raise ValueError("JWT scope claims cannot be empty")
    return names


def resolve_env_text(env_name: str | None, *, field: str, required: bool = False) -> str | None:
    if env_name is None:
        if required:
            raise SecurityConfigurationError(f"{field} environment name is required")
        return None
    normalized_name = env_name.strip()
    if not normalized_name:
        raise SecurityConfigurationError(f"{field} environment name cannot be empty")
    value = os.getenv(normalized_name)
    if value is None or not value.strip():
        raise SecurityConfigurationError(
            f"{field} environment variable is not set",
            details={"env": normalized_name},
        )
    return value.strip()


def resolve_direct_or_env(
    direct: str | None,
    env_name: str | None,
    *,
    field: str,
    required: bool = False,
) -> str | None:
    if direct is not None and env_name is not None:
        raise ValueError(f"Configure only one of {field} or {field}_env")
    if direct is not None:
        normalized = direct.strip()
        if not normalized:
            raise ValueError(f"{field} cannot be empty")
        return normalized
    return resolve_env_text(env_name, field=field, required=required)


def parse_string_values(value: Any, *, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return ()
        if normalized.startswith("["):
            try:
                parsed = json.loads(normalized)
            except json.JSONDecodeError as exc:
                raise SecurityConfigurationError(f"{field} must be a string list") from exc
            return parse_string_values(parsed, field=field)
        separator = "," if "," in normalized else None
        parts = normalized.split(separator) if separator is not None else normalized.split()
        return tuple(item.strip() for item in parts if item.strip())
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        result: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise SecurityConfigurationError(f"{field} must contain non-empty strings")
            result.append(item.strip())
        return tuple(result)
    raise SecurityConfigurationError(f"{field} must be a string or string list")


def resolve_string_values(
    direct: Any,
    env_name: str | None,
    *,
    field: str,
    required: bool = False,
) -> tuple[str, ...]:
    if direct is not None and env_name is not None:
        raise ValueError(f"Configure only one of {field} or {field}_env")
    value = direct
    if env_name is not None:
        value = resolve_env_text(env_name, field=field, required=True)
    result = parse_string_values(value, field=field)
    if required and not result:
        raise SecurityConfigurationError(f"{field} is required")
    return result


def require_https(url: str, *, field: str, allow_insecure_http: bool) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise SecurityConfigurationError(f"{field} must be an absolute URL")
    if parsed.scheme.lower() != "https" and not (
        allow_insecure_http and parsed.scheme.lower() == "http"
    ):
        raise SecurityConfigurationError(f"{field} must use HTTPS")
    return url


def provider_unavailable(provider_name: str, message: str) -> AuthProviderUnavailableError:
    return AuthProviderUnavailableError(message, details={"provider": provider_name})


def _select_jwk(
    keys: tuple[Mapping[str, Any], ...], kid: str, algorithm: str
) -> Mapping[str, Any] | None:
    for key in keys:
        if key.get("kid") != kid:
            continue
        key_algorithm = key.get("alg")
        if key_algorithm is not None and key_algorithm != algorithm:
            continue
        use = key.get("use")
        if use is not None and use != "sig":
            continue
        return key
    return None


def _jwk_key(
    injected_module: Any | None,
    jwk: Mapping[str, Any],
    algorithm: str,
    provider_name: str,
) -> Any:
    jwt_module = load_pyjwt(injected_module)
    try:
        return jwt_module.PyJWK.from_dict(dict(jwk), algorithm=algorithm).key
    except Exception as exc:
        if _is_pyjwt_error(jwt_module, exc) or isinstance(exc, (KeyError, TypeError, ValueError)):
            raise provider_unavailable(provider_name, "JWKS signing key is invalid") from exc
        raise


def _is_pyjwt_error(jwt_module: Any, exc: Exception) -> bool:
    exceptions = getattr(jwt_module, "exceptions", None)
    error_type = getattr(exceptions, "PyJWTError", None)
    return isinstance(error_type, type) and isinstance(exc, error_type)
