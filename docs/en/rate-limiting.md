# Rate limiting

Rate limits are explicit endpoint policies backed by a named limiter. The built-in limiters
use fixed windows: `in_memory` is concurrency-safe within one application process, while
`redis` uses an atomic Redis script for shared, distributed enforcement.

```python
from enterpipelite import EnterPipeApp, get

@get(
    "/search",
    rate_limit={
        "requests": 30,
        "window_seconds": 60,
        "limiter": "local",
        "partition_by": "ip",
        "bucket": "public-search",
    },
)
async def search(q: str):
    return {"query": q}

app = EnterPipeApp(
    security_config={"rate_limiters": {"local": {"type": "in_memory"}}}
).build()
```

`limit` is accepted as an alias for `requests`; `window` is accepted as an alias for
`window_seconds`. `bucket` groups routes deliberately. If it is omitted, the bucket is the
route's `METHOD:/path`, so routes have independent counters.

## Partitions

`partition_by` defaults to `consumer` and may be:

- `consumer` — the authenticated `Principal.consumer_id`; appropriate for API consumers or
  a JWT/OIDC provider configured with `consumer_claim`.
- `principal` — the authenticated subject.
- `ip` — the request client's address; suitable for public endpoints but consider proxies and
  your deployment's trusted-forwarding configuration.
- `global` — all requests share a counter.

`consumer` and `principal` require endpoint authentication and a matching principal. Use
`ip` or `global` for a public endpoint. EnterPipeLite hashes consumer and principal values
before placing them in the limiter key.

## Redis

Install Redis support and point the limiter at an environment variable containing its URL:

```bash
python -m pip install -e .[redis]
```

```python
security_config = {
    "rate_limiters": {
        "shared": {
            "type": "redis",
            "url_env": "ENTERPIPE_REDIS_URL",
            "key_prefix": "enterpipelite:rate_limit:",
        }
    }
}
```

Use the Redis limiter for more than one worker or application instance. A missing Redis URL,
missing driver, or Redis failure returns `503 rate_limiter_unavailable`; it does not allow
requests through. The in-memory limiter is normally best for development or a single-process
service.

## Headers and ordering

A successful limited response includes:

- `RateLimit-Limit`
- `RateLimit-Remaining`
- `RateLimit-Reset` (seconds until the current fixed window resets)

A rejected response is `429 rate_limit_exceeded` in the normal response envelope, includes
the same headers, and adds `Retry-After`. Custom limiters may provide their own headers; if a
denial omits the standard headers, EnterPipeLite adds `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `Retry-After` where available.

Authentication runs before limiting, and limiting runs before response-cache lookup. A cache
hit consumes a request from the selected limit. This prevents a cache from bypassing a quota.

## OpenAPI

Limited routes document `429` and `503` responses and publish an `x-enterpipe-rate-limit`
extension with `requests`, `window_seconds`, `limiter`, `partition_by`, and the effective
bucket. See [Security](security.md) for common error behavior and [custom limiter plugins](auth-plugins.md)
for implementing another algorithm or backend.
