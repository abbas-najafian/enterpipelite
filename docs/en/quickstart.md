# EnterPipeLite quickstart

Install in editable mode during development:

```bash
python -m pip install -e .[dev]
```

Create endpoints with decorators:

```python
from enterpipelite import EnterPipeApp, get

@get("/hello")
async def hello(name: str = "world"):
    return {"message": f"Hello {name}"}

app = EnterPipeApp().build()
```

Run the example app:

```bash
python -m uvicorn examples.basic_app:app --reload --env-file .env
```

EnterPipeLite reads the process environment and does not load `.env` itself. Export variables
before startup or use Uvicorn's `--env-file` option as above.

Every endpoint returns a normalized JSON envelope with `success`, `status_code`, `data`, `error`, and `meta.execution_time_ms`.

## Secure an endpoint

Use named security providers for new protected endpoints. Keep API-key digests, peppers, JWT verification keys, and service URLs in environment variables; decorators only name the provider and required scopes:

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/me", auth={"provider": "partner-keys", "scopes": ["profile:read"]})
async def me(principal: Principal):
    return {"consumer": principal.consumer_id}

app = EnterPipeApp(
    security_config={
        "stores": {"partners": {"type": "environment", "consumers_env": "PARTNER_CONSUMERS"}},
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

See the [Security overview](security.md) for the component model, [API keys](api-keys.md) for consumer configuration and rotation, and [JWT/OIDC](jwt-oidc.md) for bearer-token validation.

## Categories

Use `category` or `categories` to group endpoints in Swagger/OpenAPI:

```python
from enterpipelite import CategoryDefinition, EnterPipeApp, get

@get("/orders", category="Orders")
async def list_orders():
    return []

app = EnterPipeApp(
    categories=[CategoryDefinition("Orders", description="Order management endpoints")]
).build()
```

EnterPipeLite maps categories to OpenAPI tags. The public Python package remains lowercase (`enterpipelite`) even though the product name is EnterPipeLite.

## Database quickstart

Install the provider extra you need:

```bash
python -m pip install -e .[postgres]
```

Register data sources at app construction time and reference them from decorator operations:

```python
from enterpipelite import EnterPipeApp, get

@get(
    "/products/{product_id}",
    operations=[{
        "resource": "main_db",
        "action": "select",
        "result_name": "product",
        "params": {
            "statement": "SELECT id, name FROM products WHERE id = :product_id",
            "parameters": {"product_id": "product_id"},
            "fetch": "one",
        },
    }],
)
async def get_product(product: dict):
    return product

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {"type": "postgres", "dsn_env": "ENTERPIPE_POSTGRES_DSN"}
        }
    }
).build()
```

Use `.env` for `ENTERPIPE_POSTGRES_DSN`; do not put credentials in decorators. Resources are registered automatically, connect lazily on first use, and close during app shutdown. You can also provide JSON config in `ENTERPIPE_RESOURCES` or a JSON file path in `ENTERPIPE_RESOURCES_FILE`.

## Response caching

Response caching is opt-in per endpoint. Define the cache provider in the same app-level `resources` block, then reference it from the decorator:

```python
from enterpipelite import EnterPipeApp, get

@get("/products/{product_id}", cache={"provider": "response_cache", "ttl": 30, "key_fields": ["product_id"]})
async def cached_product(product_id: int):
    return {"id": product_id}

app = EnterPipeApp(
    resources_config={
        "resources": {
            "response_cache": {"type": "memory_cache", "ttl_seconds": 60}
        }
    }
).build()
```

`ttl`/`ttl_seconds` controls how long a response is stored. `key_fields` selects which request values identify a cached response; nested body paths such as `payload.customer_id` are supported. Cached hits skip declarative operations and the handler, so cache only read-safe, side-effect-free endpoints. Authenticated cache entries are partitioned by principal/consumer, and authentication plus rate limiting still run before cache lookup. Responses include `meta.cache_hit` so clients can see whether data came from cache. In-memory caching is process-local and is not shared or invalidated across workers; use Redis when workers or pods need shared cache state.

For Redis-backed caching, install the Redis extra and configure a Redis cache resource. Keep the URL in `.env` or the process environment:

```bash
python -m pip install -e .[redis]
```

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "response_cache": {
                "type": "redis_cache",
                "url_env": "ENTERPIPE_REDIS_URL",
                "ttl_seconds": 60,
            }
        }
    }
).build()
```

`redis_cache` is the explicit Redis cache provider. The legacy `redis` alias remains cache-compatible unless `mode: "datasource"` is set.

## Redis, Kafka, and operation pipelines

For general Redis operations, configure a `redis_data` resource and use actions such as `get`, `set`, `hget`, `hset`, `lpush`, or `publish` from endpoint operations. For Kafka, configure a `kafka` resource and use `send`/`publish`/`produce` for event publishing or bounded `consume`/`read` operations.

Each operation can define `before` and `after` callbacks. `before` transforms mapped provider params before the data source call; `after` transforms the provider result before it is injected into the handler or returned directly.
