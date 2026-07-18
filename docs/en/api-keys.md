# API keys, consumers, and rotation

The built-in `api_key` provider authenticates a named consumer through a named consumer
store. It never stores or compares plaintext API keys. A key is transformed into a
versioned, domain-separated HMAC-SHA256 digest using the pepper named by `pepper_env`; the
stored form is `v1:` followed by lowercase SHA-256 hex.

## Environment-backed consumers

The environment store reads one JSON value and reloads it when that environment value
changes. Set the pepper and the JSON value in the deployment environment, not in endpoint
source:

```text
ENTERPIPE_API_KEY_PEPPER=<long-random-secret>
PARTNER_CONSUMERS={"consumers":[{"id":"orders","display_name":"Orders service","enabled":true,"scopes":["orders:read","orders:write"],"roles":["partner"],"credentials":[{"id":"orders-key-1","digest":"v1:<digest>","status":"active"}]}]}
```

Generate a digest in a trusted provisioning process where the raw key and pepper are
available. Do not print the raw key, commit it, or put it in the JSON snapshot.

```python
from enterpipelite import api_key_digest

# Reads ENTERPIPE_API_KEY_PEPPER by default.
stored_digest = api_key_digest(raw_key)
```

The JSON root is either a `{"consumers": [...]}` object or a consumers array. A consumer
has `id`, optional `display_name`, `enabled`, `scopes`, `roles`, `metadata`, and
`credentials`. Each credential has `id`, `digest`, optional `scopes`, optional ISO-8601
`not_before`/`expires_at`, optional `metadata`, and a status:

- `active` accepts the key.
- `retiring` also accepts the key, which permits an overlap during rotation.
- `revoked` rejects the key.

A credential's effective scopes are the intersection of consumer and credential scopes. If
the credential has no scopes, it inherits all consumer scopes. Disabled consumers, revoked
credentials, future credentials, and expired credentials are rejected.

The store rejects plaintext-key field names, unknown fields, duplicate consumer IDs,
credential IDs, and digests. This makes configuration mistakes fail closed.

## Provider and endpoint

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/partner/orders", auth={"provider": "partner-keys", "scopes": ["orders:read"]})
async def orders(principal: Principal):
    return {"consumer": principal.consumer_id}

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {"type": "env", "consumers_env": "PARTNER_CONSUMERS"}
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "header": "X-API-Key",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
                "openapi_name": "PartnerApiKey",
            }
        },
    }
).build()
```

`header` defaults to `X-API-Key`; `openapi_name` is optional. Missing or invalid credentials
return a generic `401 authentication_error` and
`WWW-Authenticate: ApiKey header="X-API-Key"`, without exposing whether a consumer or key
was found.

## Rotation

For a consumer with a process-local or environment snapshot:

1. Issue a new raw key through a secure channel and calculate its digest with the current
   pepper.
2. Add a new `active` credential, or mark it `active` while keeping the existing credential
   `retiring`.
3. Allow clients to move to the new key; monitor credential IDs or consumer metadata in your
   own audit system, never raw keys.
4. Mark the old credential `revoked` after the overlap window.

Both keys map to the same consumer, and the API-key provider uses `consumer:<id>` as the
principal cache partition. Safe response-cache entries therefore survive a normal key
rotation without crossing consumer boundaries.

Changing the pepper invalidates every existing digest. Plan that as a separate migration:
re-digest every retained raw key or issue replacement keys before changing the pepper.

## Redis consumer store

Use Redis when consumers and credentials need runtime provisioning or multi-process sharing:

```python
app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {
                "type": "redis",
                "url_env": "ENTERPIPE_REDIS_URL",
                "key_prefix": "enterpipelite:security:",
            }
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

`RedisConsumerStore` is a `MutableConsumerStore`. Its mutation methods are asynchronous:

```python
await store.upsert_consumer(Consumer(...))
await store.put_credential(Credential(...))
await store.revoke_credential(credential_id)
```

Run these calls from an async provisioning command or administrative service, not at module
import. Redis atomically maintains the digest index when a credential is added, replaced, or
revoked. Configure the Redis URL through `url_env` and install `enterpipelite[redis]`.

A Redis outage is a `503 auth_provider_unavailable`, not an invalid-key response. This avoids
silently treating an identity-store failure as a client authentication failure.
