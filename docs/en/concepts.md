# Concepts

EnterPipeLite is decorator-first. Python code declares endpoint metadata, validation, authorization, and integration references. Real secrets and connection values are read from `.env`.

The current core uses FastAPI for HTTP routing and OpenAPI generation. Integrations are represented by resource providers so database, HTTP, cache, Sentry, Redis, Kafka, and future adapters can evolve independently from the endpoint API.

Resource registration is app-level and unified: pass one `resources` block to `EnterPipeApp(resources_config=...)`, or provide the same JSON through `ENTERPIPE_RESOURCES` / `ENTERPIPE_RESOURCES_FILE`. Databases, HTTP APIs, caches/Redis, Kafka, logs, Sentry, and future integrations all use the same shape: the key is the resource name, `type` selects the provider, and the remaining fields are provider-specific. Providers connect lazily on first use by default and close automatically during app shutdown, so endpoint authors do not call open/connect/close/disconnect in normal endpoint code.

Endpoint categories are a semantic layer over OpenAPI tags. Use `category` or `categories` in decorators, and Swagger UI groups operations by those categories.

## Endpoint modes

EnterPipeLite computes an endpoint mode and exposes it in OpenAPI as `x-enterpipe-mode`:

- `handler`: no declarative `operations` are configured. The programmer writes the complete business logic in the Python handler body.
- `operation`: declarative operations exist and their result is returned directly in the envelope.
- `hybrid`: declarative operations run first, and their results are injected into the handler for custom orchestration or transformation.

All modes keep the EnterPipeLite lifecycle: validation, OpenAPI, authorization, caching, exception normalization, execution-time metadata, and the normalized response envelope. Handler mode does not bypass the envelope; use `EndpointResult` when handler code needs to choose a custom HTTP status code.

Endpoint response caching follows the same resource-provider model. A cache provider is registered by name, and an endpoint opts in with `cache={...}` metadata. Cache hits return a fresh response envelope with updated execution-time metadata and skip both declarative operations and the handler. Built-in cache providers include process-local `memory_cache` and Redis-backed `redis_cache`; Redis connection URLs are referenced through env-var names such as `url_env`.

## Security

Modern endpoint security also follows a named-component model. A consumer store resolves API-key credentials, an auth provider turns request credentials into a `Principal`, and a rate limiter enforces a policy. An application may configure multiple providers of different or identical types under distinct names. Each endpoint is public or selects exactly one of those names with `auth={"provider": "name", "scopes": [...]}`; different endpoints may select different providers. Configure the named components through `EnterPipeApp(security_config=...)`, `ENTERPIPE_SECURITY`, or `ENTERPIPE_SECURITY_FILE`.

Authentication happens before rate limiting, and rate limiting happens before a response-cache lookup. Authenticated cache keys include the principal partition, so cached responses remain isolated by consumer/principal. The `Principal` can be injected into a handler by name or type annotation and is available to operations through the request context. New apps should use named security providers; mapping-only legacy API-key `auth` remains available temporarily but is deprecated. See [Security](security.md) and [the migration guide](security-migration.md).

Redis and Kafka can also be used as general data sources in endpoint `operations`. Use `redis_data` for Redis reads/writes and `kafka` for event publishing or bounded polling. Each operation can define `before` and `after` callbacks to transform mapped provider params before the data source call and normalize the provider result afterward.

The product name is EnterPipeLite, while the canonical Python import package remains lowercase `enterpipelite` for compatibility and Python packaging conventions. Core code lives under `enterpipelite.core`; data-source modules live under `enterpipelite.resources`.
