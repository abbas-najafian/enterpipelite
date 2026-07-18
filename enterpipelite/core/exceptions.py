from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class EnterPipeError(Exception):
    """Base class for normalized framework errors."""

    status_code = 500
    code = "enterpipe_error"

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.headers = dict(headers or {})


class ValidationError(EnterPipeError):
    status_code = 422
    code = "validation_error"


class UnauthorizedError(EnterPipeError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(EnterPipeError):
    status_code = 403
    code = "forbidden"


class HealthConfigurationError(EnterPipeError):
    status_code = 500
    code = "health_configuration_error"


class ResourceConfigurationError(EnterPipeError):
    status_code = 500
    code = "resource_configuration_error"


class ResourceError(EnterPipeError):
    status_code = 502
    code = "resource_error"


class SecurityConfigurationError(EnterPipeError):
    status_code = 500
    code = "security_configuration_error"


class SecurityLifecycleError(EnterPipeError):
    status_code = 500
    code = "security_lifecycle_error"


class AuthProviderUnavailableError(EnterPipeError):
    status_code = 503
    code = "auth_provider_unavailable"


class RateLimiterUnavailableError(EnterPipeError):
    status_code = 503
    code = "rate_limiter_unavailable"


class AuthenticationError(UnauthorizedError):
    code = "authentication_error"


class AuthorizationError(ForbiddenError):
    code = "authorization_error"


class RateLimitExceededError(EnterPipeError):
    status_code = 429
    code = "rate_limit_exceeded"
