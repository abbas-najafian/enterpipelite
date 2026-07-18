# JWT and OIDC bearer tokens

JWT and OIDC providers are resource-server validators. They accept an HTTP
`Authorization: Bearer <token>` credential, validate the token, and inject a `Principal`.
They do not implement browser login, authorization-code flow, redirect callbacks, token
issuance, refresh-token exchange, or client-secret authentication. Keep those flows at your
identity provider or a dedicated client application.

Install the optional verifier dependency:

```bash
python -m pip install -e .[security]
```

Both providers require an explicit `algorithms` allowlist. They validate standard JWT
signature and time claims, and validate issuer/audience whenever configured or required.
Scopes are collected from `scope` and `scp` by default; use `scope_claims` to change that
list. `consumer_claim` optionally maps a token claim to `Principal.consumer_id` for
consumer-based rate limits.

## Static-key JWTs

A JWT provider configures exactly one key source: `verification_key_env`, `secret_env`, or
JWKS (`jwks_url` or `jwks_url_env`). The first two fields name environment variables and are
appropriate for a public verification key or a symmetric secret respectively.

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/me", auth={"provider": "access-token", "scopes": ["profile:read"]})
async def me(principal: Principal):
    return {"subject": principal.subject}

app = EnterPipeApp(
    security_config={
        "auth_providers": {
            "access-token": {
                "type": "jwt",
                "algorithms": ["RS256"],
                "verification_key_env": "ACCESS_TOKEN_PUBLIC_KEY",
                "issuer_env": "ACCESS_TOKEN_ISSUER",
                "audiences_env": "ACCESS_TOKEN_AUDIENCES",
                "consumer_claim": "tenant_id",
                "scheme_name": "AccessToken",
            }
        }
    }
).build()
```

`issuer` may be supplied directly when it is non-secret, or through `issuer_env`. Likewise,
use either `audiences` or `audiences_env`; do not supply both forms of either option.

## JWKS JWTs and key rotation

For an issuer that exposes a JWKS document, configure its URL instead of a static key:

```python
security_config = {
    "auth_providers": {
        "access-token": {
            "type": "jwt",
            "algorithms": ["RS256"],
            "jwks_url_env": "ACCESS_TOKEN_JWKS_URL",
            "issuer_env": "ACCESS_TOKEN_ISSUER",
            "audiences": ["orders-api"],
            "jwks_ttl_seconds": 300,
            "request_timeout_seconds": 10,
        }
    }
}
```

JWKS keys are cached for 300 seconds by default. An unknown `kid` triggers one refresh so a
normal issuer key rotation can take effect before the TTL expires. Retrieval or validation
infrastructure failures return `503 auth_provider_unavailable`; malformed, expired,
wrong-issuer, wrong-audience, or disallowed-algorithm tokens return generic `401`
`authentication_error` with `WWW-Authenticate: Bearer error="invalid_token"`.

## OIDC discovery

OIDC derives issuer and JWKS information from OpenID Connect discovery. It requires exactly
one of `discovery_url` or `discovery_url_env`, one of `audiences` or `audiences_env`, and an
explicit algorithm allowlist.

```python
security_config = {
    "auth_providers": {
        "company-oidc": {
            "type": "oidc",
            "discovery_url_env": "COMPANY_OIDC_DISCOVERY_URL",
            "audiences": ["orders-api"],
            "algorithms": ["RS256"],
            "scope_claims": ["scope", "scp"],
            "discovery_ttl_seconds": 300,
            "jwks_ttl_seconds": 300,
        }
    }
}
```

`oauth2` is an alias for the built-in `oidc` provider type. OIDC discovery, the advertised
issuer, and the advertised JWKS URL must use HTTPS. `allow_insecure_http: true` exists only
for controlled local/test environments and should not be used for deployments. Discovery and
JWKS documents are cached; an unknown `kid` refreshes JWKS once.

## Endpoint requirements and OpenAPI

```python
@get(
    "/reports",
    auth={"provider": "company-oidc", "scopes": ["reports:read"], "roles": ["analyst"]},
)
async def reports(principal: Principal):
    return {"subject": principal.subject}
```

Every listed scope and role is required. JWT and OIDC roles are empty unless a custom provider
adds them, so do not declare role requirements for the built-in JWT/OIDC providers unless you
provide that behavior yourself.

JWT providers publish an HTTP Bearer security scheme with `bearerFormat: JWT`. OIDC providers
publish an `openIdConnect` scheme whose URL is the configured discovery URL; generating
OpenAPI does not fetch discovery metadata. See [Security](security.md) for common errors and
[custom providers](auth-plugins.md) when token claims need custom authorization logic.
