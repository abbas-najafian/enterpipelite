# Migrating plaintext API-key configuration

EnterPipeLite `1.0.0a2` removes the old plaintext API-key configuration path. `ENTERPIPE_CLIENTS` and an `auth` mapping that does not select exactly one named provider are no longer supported. The deprecated one-item `providers=["name"]` alias remains accepted with a warning during the 1.x migration period; new code must use singular `provider`. Applications must use named security providers and consumer stores before upgrading.

## Removed form

Do not keep this environment variable or endpoint declaration:

```text
ENTERPIPE_CLIENTS=raw-key-one,raw-key-two
```

```python
@get("/orders", auth={"scopes": ["orders:read"]})
async def orders():
    return []
```

The removed format stored reusable credentials in plaintext configuration. Delete it from `.env`, deployment manifests, secret managers, CI variables, and generated configuration after migration.

## Required form

1. Keep the inventory of current raw client keys only in a secure provisioning system.
2. Create a long random API-key pepper in `ENTERPIPE_API_KEY_PEPPER`.
3. Calculate `api_key_digest(raw_key)` for every key that will remain valid.
4. Store only consumer metadata and versioned digests in an environment or Redis consumer store.
5. Configure a named `api_key` provider and update every protected endpoint to reference it with singular `provider`.
6. Deploy and test the named-provider configuration before upgrading the runtime to `1.0.0a2`.

```python
from enterpipelite import EnterPipeApp, get

@get("/orders", auth={"provider": "partner-keys", "scopes": ["orders:read"]})
async def orders():
    return []

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {"type": "environment", "consumers_env": "PARTNER_CONSUMERS"}
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
            }
        },
    }
).build()
```

A minimal `PARTNER_CONSUMERS` document is:

```json
{
  "consumers": [
    {
      "id": "orders-client",
      "enabled": true,
      "scopes": ["orders:read"],
      "credentials": [
        {"id": "orders-client-key-1", "digest": "v1:<digest>", "status": "active"}
      ]
    }
  ]
}
```

The client can continue sending the same raw value in `X-API-Key`; only server-side storage changes. For forced replacement, add a second credential, keep the old one `retiring` for a bounded overlap, then revoke it. See [API keys, consumers, and rotation](api-keys.md).

## Upgrade checks

- Search deployment configuration for `ENTERPIPE_CLIENTS` and remove every occurrence.
- Search endpoint decorators for `auth={...}` declarations without `provider` and for the removed `providers` key.
- Confirm every referenced provider and store exists when the app is built.
- Test `401 authentication_error`, `403 authorization_error`, OpenAPI security schemes, scope/role enforcement, and principal injection.
- Confirm authenticated response caching remains consumer-isolated. A consumer's cache partition is stable across credential rotation.
- Never place raw keys, peppers, JWT secrets, or Redis credentials in source or decorator metadata.

See [Security](security.md) for the component model and [JWT/OIDC](jwt-oidc.md) when replacing API keys with bearer tokens.
