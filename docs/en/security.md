# Security

EnterPipeLite security is configured as named components: consumer stores hold API-key
records, auth providers create a `Principal`, and rate limiters enforce endpoint policies.
Endpoint decorators reference a provider or limiter by name; secrets and runtime values stay
in environment variables.

Install JWT/OIDC support when needed:

```bash
python -m pip install -e .[security]
```

Install Redis support separately when using Redis consumer stores or distributed limits:

```bash
python -m pip install -e .[redis]
```

## Configure named components

Pass a JSON-compatible mapping to `EnterPipeApp(security_config=...)`, or expose the same
JSON through `ENTERPIPE_SECURITY`. `ENTERPIPE_SECURITY_FILE` may instead name a JSON file.
Configuration rejects the reserved inline fields `secret`, `pepper`, `api_key`, `api-key`,
`apikey`, `client_secret`, and `private_key`: use an `*_env` field that names the environment
variable instead. Custom plugins must apply the same rule to any additional secret-bearing
field names they introduce.

```python
from enterpipelite import EnterPipeApp, Principal, get

@get(
    "/orders",
    auth={"provider": "partner-keys", "scopes": ["orders:read"]},
    rate_limit={"requests": 60, "window_seconds": 60, "limiter": "local"},
)
async def list_orders(principal: Principal):
    return {"consumer": principal.consumer_id, "orders": []}

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {
                "type": "environment",
                "consumers_env": "PARTNER_CONSUMERS",
            }
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
            }
        },
        "rate_limiters": {"local": {"type": "in_memory"}},
    }
).build()
```

`Principal` is injected when the handler has a parameter named `principal` or annotated as
`Principal`; it is not rendered as request input in OpenAPI. The principal also reaches
operation callbacks and resource providers through the request context.

An application may configure many named auth providers, including multiple instances with the
same `type`. The configuration key is the provider instance name; `type` selects the reusable
factory. Different endpoints may select different instances, but each endpoint selects at most
one provider with `auth={"provider": "name"}`. Omit `auth` for a public endpoint.

During the 1.x migration period, a one-item `providers=["name"]` declaration is accepted with a
deprecation warning. Empty or multi-item lists are invalid; EnterPipeLite never falls back across
providers on one endpoint. Use `optional: true` only when the endpoint can safely serve an
anonymous request with credentials absent. Invalid supplied credentials still return `401`.

## Request behavior

The lifecycle is authentication, rate limiting, validation, caching, operations, and handler
execution. Thus a cached response still authenticates and counts against an endpoint rate
limit. Authenticated response-cache keys include the principal cache partition so one
principal's cached response is not served to another.

Security failures use the normal response envelope:

```json
{
  "success": false,
  "status_code": 401,
  "data": null,
  "error": {"code": "authentication_error", "message": "Authentication credentials are missing or invalid"},
  "meta": {"execution_time_ms": 1.23}
}
```

Typical outcomes are:

- `401 authentication_error` for missing or invalid credentials, with the provider challenge
  in `WWW-Authenticate`.
- `403 authorization_error` when an authenticated principal lacks required scopes or roles.
- `429 rate_limit_exceeded` with `RateLimit-*` and `Retry-After` headers when applicable.
- `503 auth_provider_unavailable` or `rate_limiter_unavailable` when a remote security
  dependency cannot be used.
- `500 security_configuration_error` for invalid configuration or a missing named component.

## OpenAPI

Providers that expose an OpenAPI definition add their scheme to
`components.securitySchemes`. API keys use an OpenAPI `apiKey` header scheme, JWT uses HTTP
Bearer/JWT, and OIDC uses `openIdConnect`. Protected routes document `401` and `403`; limited
routes document `429` and `503`. Routes also expose required scopes/roles and rate-limit
metadata through `x-enterpipe-*` extensions.

## Guides

- [API keys, consumers, and rotation](api-keys.md)
- [JWT and OIDC bearer tokens](jwt-oidc.md)
- [Rate limiting](rate-limiting.md)
- [Custom auth, store, and limiter plugins](auth-plugins.md)
- [Migrating legacy API-key configuration](security-migration.md)
