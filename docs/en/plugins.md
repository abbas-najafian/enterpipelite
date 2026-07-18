# Writing datasource plugins

A datasource plugin is a named `ResourceProvider` that executes `ResourceOperation` objects. Databases, HTTP APIs, the built-in Redis cache provider, Kafka, logs, Sentry, and future integrations all follow this same contract and are introduced to the app through the same `resources` block.

## Provider skeleton

```python
from collections.abc import Mapping
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation, ResourceProvider

class MyProvider(ResourceProvider):
    def validate_operation(self, operation: ResourceOperation) -> None:
        if operation.action not in {"read", "write"}:
            raise ResourceConfigurationError("Unsupported MyProvider action")

    async def connect(self) -> None:
        ...  # create pool/client lazily

    async def close(self) -> None:
        ...  # close pool/client
        await super().close()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        try:
            ...
        except Exception as exc:
            raise ResourceError("My provider operation failed") from exc
```

`validate_operation()` is the provider's build-time configuration hook. EnterPipeLite calls it for decorator-declared operations while the app is built, before any provider connection or request execution. Validate supported actions, required parameter names, mutually exclusive fields, and other checks that need no secret or network access. Raise `ResourceConfigurationError` with safe details for invalid configuration. Keep credential lookup, file/network access that can change at runtime, and mapped request-value validation in `execute()`; the hook must not connect to external systems or expose secrets.

## Entry point

Plugin packages can expose a factory:

```python
def create_provider(name: str, config: Mapping[str, Any]) -> MyProvider:
    return MyProvider(name, ...)

plugin = create_provider
```

`pyproject.toml`:

```toml
[project.entry-points."enterpipelite.resource_providers"]
myprovider = "my_package.provider:plugin"
```

## App configuration

Users enable a plugin by adding a resource entry whose `type` matches the entry-point name:

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "events": {
                "type": "myprovider",
                "client_config_env": "EVENTS_CONFIG",
            }
        }
    }
).build()
```

Do not create provider-specific top-level config sections; all integrations share the same `resources` block.

## Built-in Redis cache provider

Redis response caching is available as a built-in `CacheProvider` implementation. Install the optional extra and reference an environment variable that contains the Redis URL:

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

Endpoint decorators keep using the same cache metadata, for example `cache={"provider": "response_cache", "ttl": 30}`. Redis cache values are JSON-serialized, and provider `clear()` deletes only keys under the configured prefix.

## Built-in Redis and Kafka data sources

Use `redis_data` or `redis_datasource` when Redis is a general endpoint operation data source. Use `redis_cache` when Redis backs response caching. The legacy `redis` alias remains cache-compatible unless `mode: "datasource"` is set.

Use `kafka` for event publishing and bounded reads. Kafka config references environment variable names such as `bootstrap_servers_env`, `sasl_username_env`, and `sasl_password_env`; do not put real credentials in source.

Operation-level `before` and `after` callbacks form a small pipeline around each data source call. They can transform mapped provider params before execution and normalize provider results after execution.

## Security plugins

Authentication, consumer stores, and rate limiters use separate contracts and entry-point groups from datasource providers. See [Security plugins](auth-plugins.md) for `enterpipelite.auth_providers`, `enterpipelite.consumer_stores`, and `enterpipelite.rate_limiters`, including lifecycle and error-handling requirements.

## Rules

- Do not import optional client libraries at core package import time.
- Implement `validate_operation()` for deterministic, network-free build-time checks.
- Use `ensure_connected()` before executing operations.
- Keep secrets in env vars; config should reference env var names.
- Raise `ResourceConfigurationError` for missing config or missing optional drivers.
- Raise `ResourceError` for runtime datasource failures.
