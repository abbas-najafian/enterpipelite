"""Authentication provider contracts, implementations, and plugins."""

from .api_key import (
    ApiKeyAuthProvider,
    api_key_digest,
    compare_api_key_digest,
    hash_api_key,
    is_api_key_digest,
    parse_api_key_digest,
)
from .base import AuthProvider
from .jwt import JwtAuthProvider
from .oidc import OidcAuthProvider
from .plugins import (
    AUTH_PROVIDER_ENTRY_POINT_GROUP,
    AuthProviderFactory,
    clear_auth_provider_plugin_cache,
    discover_auth_provider_plugins,
)

__all__ = [
    "AUTH_PROVIDER_ENTRY_POINT_GROUP",
    "ApiKeyAuthProvider",
    "AuthProvider",
    "AuthProviderFactory",
    "JwtAuthProvider",
    "OidcAuthProvider",
    "api_key_digest",
    "clear_auth_provider_plugin_cache",
    "compare_api_key_digest",
    "discover_auth_provider_plugins",
    "hash_api_key",
    "is_api_key_digest",
    "parse_api_key_digest",
]
