# Security plugins

Security extensions are separate from datasource plugins. EnterPipeLite discovers three
entry-point groups during security configuration:

| Component | Entry-point group | Factory contract |
| --- | --- | --- |
| Consumer store | `enterpipelite.consumer_stores` | `create_store(name, config) -> ConsumerStore` |
| Auth provider | `enterpipelite.auth_providers` | `create_provider(name, config[, stores]) -> AuthProvider` |
| Rate limiter | `enterpipelite.rate_limiters` | `create_limiter(name, config) -> RateLimiter` |

An entry point may load a factory callable directly or a module/object exposing the named
factory method. Type names are normalized to lowercase. Built-in names are protected, so a
plugin cannot override `api_key`, `jwt`, `oidc`/`oauth2`, `env`/`environment`, `redis`, or
`in_memory`/`memory` where those names apply.

## Package metadata

```toml
[project.entry-points."enterpipelite.auth_providers"]
signed-request = "my_security.auth:create_provider"

[project.entry-points."enterpipelite.consumer_stores"]
partner-db = "my_security.store:create_store"

[project.entry-points."enterpipelite.rate_limiters"]
sliding-window = "my_security.limits:create_limiter"
```

The app discovers entry points by default. Set `include_security_entry_points=False` on
`EnterPipeApp` only when discovery must be disabled, for example in a tightly controlled test
environment.

## Auth provider contract

```python
from collections.abc import Mapping
from fastapi import Request

from enterpipelite.security import AuthRequirement, Principal
from enterpipelite.security.auth.base import AuthProvider

class SignedRequestProvider(AuthProvider):
    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        # Return None only when this provider's credentials are absent.
        # Raise AuthenticationError for present but invalid credentials.
        return Principal(subject="subject", provider=self.name, scopes={"orders:read"})

    async def authorize(self, principal: Principal, requirement: AuthRequirement) -> bool:
        return True

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": "SignedRequest"}


def create_provider(name: str, config: Mapping[str, object]) -> AuthProvider:
    return SignedRequestProvider(name)
```

An auth factory may also accept a third `stores` argument, the configured consumer-store
registry. EnterPipeLite preserves compatibility with two-argument auth factories. The manager
performs common scope and role checks after authentication and then calls `authorize`.
Implement `openapi_definition()` to return an `AuthOpenAPIDefinition` when a provider should
appear in OpenAPI, and override `capabilities` when appropriate.

## Store and limiter contracts

A consumer store implements asynchronous `get_consumer(consumer_id)` and
`get_credential(kind, identifier)`. A writable store should subclass `MutableConsumerStore`
and implement `upsert_consumer`, `put_credential`, and `revoke_credential` for provisioning
and rotation.

A limiter implements asynchronous `check(RateLimitRequest) -> RateLimitDecision`. Its decision
must state whether the request is allowed, the limit, remaining requests, reset timing, and
optional headers. Raise `RateLimiterUnavailableError` when the backing service cannot enforce
the policy so requests fail closed with `503`.

## Configure a plugin

```python
from enterpipelite import EnterPipeApp

app = EnterPipeApp(
    security_config={
        "stores": {"partners": {"type": "partner-db", "dsn_env": "PARTNER_DSN"}},
        "auth_providers": {
            "signed": {"type": "signed-request", "store": "partners"}
        },
        "rate_limiters": {"fair": {"type": "sliding-window", "url_env": "REDIS_URL"}},
    }
).build()
```

The entry-point `type` identifies a factory, not a single provider instance. The same factory may
be used by several differently named entries in `auth_providers`, each with independent settings.
Different endpoints may select those names independently, while one endpoint selects at most one
provider.

Factories should validate their own non-secret settings and obtain secrets from named
environment variables. Security components inherit a lazy, concurrency-safe lifecycle:
`ensure_connected()` runs on first use and `EnterPipeApp` closes components in reverse
dependency order at shutdown. Set `eager_security=True` to connect all configured stores,
providers, and limiters at startup.

For datasource/resource plugins, see [Writing datasource plugins](plugins.md). For built-in
provider configuration, see [Security](security.md).
