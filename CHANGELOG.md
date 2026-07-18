# Changelog

All notable changes to EnterPipeLite are documented here. The project follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning.

## [Unreleased]

## [1.0.0a2] - 2026-07-18

### Added

- SQL-file and TOML database statement catalogs with configured roots, named TOML statements, file-metadata-aware caching, and controlled reload behavior.
- Build-time `ResourceProvider.validate_operation()` checks for declarative resource configuration.
- Canonical project, repository, issue tracker, and changelog URLs in package metadata.

### Changed

- The CRUD table example now shares SQL through a packaged `[statements]` catalog and resolves its root from `__file__`.
- Database, plugin, cache, release, and security migration guidance is mirrored in English and Persian.
- External provider templates and container deployment references now target `1.0.0a2`.

### Removed

- The plaintext `ENTERPIPE_CLIENTS` authentication compatibility path and auth declarations that do not select exactly one named provider. Migrate to digest-only consumer stores and singular `auth={"provider": "name"}`; the deprecated one-item `providers` alias remains warning-only during the 1.x migration period.

### Security

- Statement catalog paths are constrained to the configured root; file and statement selectors are configuration and must never come from request input.
- Query catalogs should be deployed read-only, and malformed reloads fail rather than silently executing stale SQL.

## [1.0.0a1] - 2026-07-15

### Added

- Decorator-first REST endpoint declarations backed by FastAPI and OpenAPI.
- Normalized success and error response envelopes with execution-time metadata.
- Plugin-shaped database, HTTP, Redis, Kafka, caching, and Sentry resources.
- Named API-key, JWT, OIDC, custom authentication, and fixed-window rate limiting.
- Multiple named auth provider instances with one selected provider per endpoint.
- English and Persian documentation, examples, and external provider templates.
- Opt-in liveness, startup, readiness, and draining health probes.
- A non-root Docker reference application and raw/Kustomize Kubernetes deployment templates.

### Security

- Versioned HMAC-SHA256 API-key digests with environment-backed peppers.
- Lazy OIDC discovery/JWKS access and explicit JWT algorithm allowlists.
- Environment-backed secret configuration and normalized authentication errors.

[Unreleased]: https://github.com/abbas-najafian/enterpipelite/compare/v1.0.0a2...HEAD
[1.0.0a2]: https://github.com/abbas-najafian/enterpipelite/compare/v1.0.0a1...v1.0.0a2
[1.0.0a1]: https://github.com/abbas-najafian/enterpipelite/releases/tag/v1.0.0a1
