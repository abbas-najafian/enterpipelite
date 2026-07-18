from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections.abc import Mapping
from typing import Any

from fastapi import Request

from enterpipelite.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    SecurityConfigurationError,
)
from enterpipelite.security.models import (
    AuthOpenAPIDefinition,
    AuthProviderCapabilities,
    AuthRequirement,
    Principal,
)
from enterpipelite.security.stores.base import ConsumerStore

from .base import AuthProvider

_API_KEY_DIGEST_VERSION = "v1"
_API_KEY_DOMAIN = b"enterpipelite:api-key:v1\x00"
_DIGEST_PATTERN = re.compile(r"^v1:[0-9a-f]{64}$")
_DEFAULT_HEADER = "X-API-Key"
_DEFAULT_PEPPER_ENV = "ENTERPIPE_API_KEY_PEPPER"


def api_key_digest(
    api_key: str,
    *,
    pepper: str | bytes | None = None,
    pepper_env: str = _DEFAULT_PEPPER_ENV,
) -> str:
    """Return a domain-separated, versioned HMAC-SHA256 API-key digest."""

    raw_key = _validate_api_key(api_key)
    secret = _resolve_pepper(pepper=pepper, pepper_env=pepper_env)
    digest = hmac.new(secret, _API_KEY_DOMAIN + raw_key.encode("utf-8"), hashlib.sha256)
    return f"{_API_KEY_DIGEST_VERSION}:{digest.hexdigest()}"


def parse_api_key_digest(value: str) -> tuple[str, bytes]:
    """Strictly parse a supported API-key digest without accepting ambiguous encodings."""

    if not isinstance(value, str) or _DIGEST_PATTERN.fullmatch(value) is None:
        raise ValueError("API-key digest must use the v1:<lowercase-sha256-hex> format")
    version, encoded = value.split(":", 1)
    return version, bytes.fromhex(encoded)


def is_api_key_digest(value: str) -> bool:
    try:
        parse_api_key_digest(value)
    except (TypeError, ValueError):
        return False
    return True


def compare_api_key_digest(
    api_key: str,
    digest: str,
    *,
    pepper: str | bytes | None = None,
    pepper_env: str = _DEFAULT_PEPPER_ENV,
) -> bool:
    """Compare an API key to a stored digest in constant time."""

    try:
        parse_api_key_digest(digest)
        candidate = api_key_digest(api_key, pepper=pepper, pepper_env=pepper_env)
    except (SecurityConfigurationError, TypeError, ValueError):
        if isinstance(pepper, (str, bytes)) or os.getenv(pepper_env):
            return False
        raise
    return hmac.compare_digest(candidate, digest)


class ApiKeyAuthProvider(AuthProvider):
    """Authenticate HMAC-digested API keys against a named consumer store."""

    def __init__(
        self,
        name: str,
        *,
        store: ConsumerStore,
        header: str = _DEFAULT_HEADER,
        pepper_env: str = _DEFAULT_PEPPER_ENV,
        openapi_name: str | None = None,
    ) -> None:
        super().__init__(name)
        normalized_header = header.strip()
        if not normalized_header:
            raise ValueError("API-key header cannot be empty")
        normalized_pepper_env = pepper_env.strip()
        if not normalized_pepper_env:
            raise ValueError("API-key pepper_env cannot be empty")
        self.store = store
        self.header = normalized_header
        self.pepper_env = normalized_pepper_env
        self.openapi_name = openapi_name or _openapi_name(name)

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities(supports_challenge=True, supports_openapi=True)

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        raw_key = request.headers.get(self.header)
        if raw_key is None:
            return None
        try:
            digest = api_key_digest(raw_key, pepper_env=self.pepper_env)
        except ValueError as exc:
            raise self._invalid_credentials() from exc

        resolved = await self.store.get_credential("api_key", digest)
        if resolved is None or not hmac.compare_digest(resolved.credential.digest, digest):
            raise self._invalid_credentials()
        if not resolved.is_valid_at():
            raise self._invalid_credentials()

        scopes = resolved.effective_scopes
        if not requirement.scopes.issubset(scopes):
            raise AuthorizationError("Authenticated principal is not authorized")

        consumer = resolved.consumer
        credential = resolved.credential
        return Principal(
            subject=consumer.id,
            provider=self.name,
            consumer_id=consumer.id,
            credential_id=credential.id,
            cache_partition=f"consumer:{consumer.id}",
            scopes=scopes,
            roles=consumer.roles,
            claims={
                "consumer_display_name": consumer.display_name,
                "credential_status": credential.status,
            },
        )

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": f'ApiKey header="{self.header}"'}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return AuthOpenAPIDefinition(
            name=self.openapi_name,
            scheme={"type": "apiKey", "in": "header", "name": self.header},
        )

    def _invalid_credentials(self) -> AuthenticationError:
        return AuthenticationError(
            "Authentication credentials are missing or invalid",
            headers=self.challenge_headers(AuthRequirement(provider=self.name)),
        )


def create_provider(
    name: str,
    config: Mapping[str, Any],
    stores: Mapping[str, ConsumerStore] | Any,
) -> ApiKeyAuthProvider:
    store_name = str(config.get("store", "")).strip()
    if not store_name:
        raise SecurityConfigurationError(
            "API-key auth provider requires a consumer store",
            details={"provider": name},
        )
    try:
        store = (
            stores.get_optional(store_name)
            if hasattr(stores, "get_optional")
            else stores.get(store_name)
        )
    except KeyError as exc:
        raise SecurityConfigurationError(
            "API-key auth provider consumer store is not registered",
            details={"provider": name, "store": store_name},
        ) from exc
    if store is None or not isinstance(store, ConsumerStore):
        raise SecurityConfigurationError(
            "API-key auth provider consumer store is not registered",
            details={"provider": name, "store": store_name},
        )
    return ApiKeyAuthProvider(
        name,
        store=store,
        header=str(config.get("header", config.get("header_name", _DEFAULT_HEADER))),
        pepper_env=str(config.get("pepper_env", _DEFAULT_PEPPER_ENV)),
        openapi_name=(str(config["openapi_name"]) if "openapi_name" in config else None),
    )


def _resolve_pepper(*, pepper: str | bytes | None, pepper_env: str) -> bytes:
    if pepper is None:
        if not pepper_env.strip():
            raise SecurityConfigurationError("API-key pepper environment name is required")
        pepper = os.getenv(pepper_env)
        if pepper is None or not pepper:
            raise SecurityConfigurationError(
                "API-key pepper environment variable is not set",
                details={"env": pepper_env},
            )
    if isinstance(pepper, str):
        secret = pepper.encode("utf-8")
    elif isinstance(pepper, bytes):
        secret = pepper
    else:
        raise TypeError("API-key pepper must be text or bytes")
    if not secret:
        raise ValueError("API-key pepper cannot be empty")
    return secret


def _validate_api_key(api_key: str) -> str:
    if not isinstance(api_key, str):
        raise TypeError("API key must be text")
    if not api_key or api_key != api_key.strip():
        raise ValueError("API key cannot be empty or surrounded by whitespace")
    if any(ord(character) < 32 or ord(character) == 127 for character in api_key):
        raise ValueError("API key cannot contain control characters")
    return api_key


def _openapi_name(name: str) -> str:
    words = re.split(r"[^A-Za-z0-9]+", name)
    suffix = "".join(word[:1].upper() + word[1:] for word in words if word)
    return f"{suffix or 'EnterPipe'}ApiKey"


hash_api_key = api_key_digest
plugin = create_provider
