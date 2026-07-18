# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

EnterPipeLite 1.0 is an installable Python module for defining REST APIs with minimal application code. Endpoint behavior is declared primarily through Python decorators; runtime secrets and connection/authentication values belong in `.env`, not in source or separate JSON endpoint configuration files.

## Commands

After installing development dependencies, use these commands from the repository root:

- Install for development: `python -m pip install -e .[dev]`
- Run non-integration tests: `python -m pytest --ignore=tests/integration`
- Run all tests, including env-gated integration tests: `python -m pytest`
- Run a single test: `python -m pytest tests/core/test_endpoint.py::test_ep_registers_endpoint`
- Lint: `python -m ruff check .`
- Format: `python -m ruff format .`
- Format check: `python -m ruff format --check .`
- Type-check: `python -m mypy enterpipelite`
- Run the basic example app with `.env`: `python -m uvicorn examples.basic_app:app --reload --env-file .env`

Optional database extras:

- PostgreSQL: `python -m pip install -e .[postgres]`
- MySQL: `python -m pip install -e .[mysql]`
- SQL Server: `python -m pip install -e .[mssql]`

## Architecture

EnterPipeLite uses FastAPI as the HTTP/OpenAPI foundation while keeping integrations plugin-shaped.

The core request flow is:

1. `@ep(...)` or a shortcut decorator such as `@get(...)` / `@post(...)` records a function as an `EndpointDefinition` in `enterpipelite/core/registry.py`.
2. `enterpipelite/core/router.py` walks the registry and builds FastAPI routes. It preserves/synthesizes route signatures for scalar parameters and decorator-declared JSON bodies, while hiding operation-injected result parameters from OpenAPI request input.
3. `enterpipelite/core/engine.py` runs the endpoint lifecycle: request context, named-provider authentication, scope/role authorization, rate limiting, validation, declarative resource operations, handler execution, exception normalization, and response-envelope creation. Authenticated `Principal` values are available through request context and can be injected into handlers.
4. `enterpipelite/core/response.py` defines the normalized JSON envelope. Successful and failed JSON API responses include `success`, `status_code`, `data`, `error`, and `meta.execution_time_ms`.
5. `EnterPipeApp.build()` in `enterpipelite/core/app.py` creates the FastAPI app, installs middleware/exception handlers, validates named security/resource references, manages their lifecycles, includes generated routes, and adds provider-defined OpenAPI security schemes plus rate-limit metadata.

Security integrations live under `enterpipelite/security/`:

- `models.py` defines immutable consumers, API-key credentials, authenticated principals, endpoint auth requirements, and rate-limit policy/request/decision records.
- `registry.py` keeps named consumer stores, auth providers, and rate limiters in separate typed registries; multiple auth provider instances may share a type when their names differ. `manager.py` resolves exactly one provider selected by each protected endpoint, applies shared scope/role authorization, and coordinates rate limiting.
- `stores/environment.py` loads immutable consumer and HMAC-digest records from JSON in an environment variable. `stores/redis.py` supports mutable consumer provisioning, credential rotation/revocation, and atomic digest indexes.
- `auth/api_key.py` implements domain-separated versioned HMAC-SHA256 API keys. `auth/jwt.py` validates bearer JWTs from env-backed keys or JWKS. `auth/oidc.py` is a bearer-token resource-server validator using OIDC discovery/JWKS; it does not implement browser login, token issuance, refresh, or authorization-code exchange.
- `limits/memory.py` and `limits/redis.py` implement fixed-window rate limiting. Security plugins use `enterpipelite.auth_providers`, `enterpipelite.consumer_stores`, and `enterpipelite.rate_limiters`; protected built-in type names cannot be overridden.
- Security configuration uses named `stores`, `auth_providers`, and `rate_limiters` sections loaded from `ENTERPIPE_SECURITY` or `ENTERPIPE_SECURITY_FILE`. Secret values stay in dedicated environment variables referenced through `*_env` fields.

Resource integrations live under `enterpipelite/resources/`:

- `base.py` defines the `ResourceProvider` / `ResourceOperation` contracts, including the network-free build-time `validate_operation()` hook.
- `http.py` provides a working outbound HTTP provider using `httpx` with base URL, timeout, headers, API-key-from-env, and JSON forwarding support.
- `database.py` defines common database provider behavior, fetch modes, and TOML statement catalogs rooted by provider configuration.
- `postgres.py`, `mysql.py`, and `mssql.py` implement PostgreSQL/MySQL/SQL Server providers using optional extras and connection pools.
- `sql_utils.py` compiles shared `:name` SQL placeholders into driver-specific positional placeholders and normalizes database rows into JSON-safe values.
- `cache.py` and `sentry.py` define extension points for optional Redis caching and Sentry reporting.

Decorator `operations` run before the handler. If a handler accepts an operation `result_name`, that result is injected into the handler; otherwise operation results are returned directly in the response envelope.

## Product constraints

- Keep endpoint definitions decorator-first and concise. Developers may still implement custom business orchestration inside endpoint handlers.
- Generate accurate OpenAPI/Swagger documentation from function signatures and decorator-declared JSON schemas, validation rules, response metadata, and security requirements.
- Secrets and concrete database/authentication credentials must come from `.env`. Decorators and source code should reference named resources/settings rather than embed secret values.
- Database providers must use connection pooling, support configurable timeouts, and execute parameterized statements/functions/stored procedures. Never interpolate endpoint input into SQL.
- Treat databases, outbound HTTP services, Redis, Kafka, auth providers, consumer stores, rate limiters, and future integrations as plugins behind stable interfaces. Multiple named instances of each resource/security type must be configurable.
- Keep container support opt-in: health routes are disabled by default, the package installs no signal handlers, and production guidance prefers one Uvicorn worker per pod with external shared state.
- Named API-key authentication stores only versioned HMAC digests; plaintext API-key configuration is not supported.
- OIDC support is resource-server bearer-token validation only. Do not imply login redirects, authorization-code flows, token issuance/refresh, client-secret exchange, or identity-provider management.
- Exception handling must normalize failures into the common response format and appropriate HTTP status codes. Sentry reporting and Redis response caching must be optional and configuration-driven.
- Keep module source, tests, examples, and documentation in separate trees.
- Maintain user documentation and examples in both Persian and English.
- Treat documented top-level/resource/security plugin contracts as the public API; record compatibility changes in CHANGELOG.md and follow docs/en/release-policy.md.
- Keep prompt history in `PROMPT.md` unless the user later asks to split it into a numbered prompt-history directory.
