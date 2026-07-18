# Redis data sources

EnterPipeLite supports Redis in two separate roles:

- `redis_cache` for endpoint response caching.
- `redis_data` / `redis_datasource` for general Redis read/write operations in endpoint `operations`.

Install the Redis extra:

```bash
python -m pip install -e .[redis]
```

Configure Redis through the unified `resources` block. Keep the real Redis URL in `.env` or the process environment:

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "redis_store": {
                "type": "redis_data",
                "url_env": "ENTERPIPE_REDIS_URL",
                "key_prefix": "app:",
            }
        }
    }
).build()
```

Use Redis from endpoint operations:

```python
@get(
    "/profiles/{user_id}",
    operations=[{
        "resource": "redis_store",
        "action": "get",
        "result_name": "profile",
        "params": {"parameters": {"key": "user_id"}},
    }],
)
async def read_profile(profile: dict | None):
    return profile
```

Supported initial actions include `get`, `set`, `delete`, `exists`, `expire`, `incr`, `decr`, `hget`, `hset`, `hgetall`, `lpush`, `rpush`, `lrange`, and `publish`.

Use `redis_cache` for response caching. The legacy `redis` alias remains cache-compatible; use `redis_data` for general datasource operations.
