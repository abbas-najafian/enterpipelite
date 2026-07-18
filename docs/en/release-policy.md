# Release and compatibility policy

EnterPipeLite `1.0.0a2` is an Alpha prerelease. Python 3.11 through 3.14 are supported when the
release CI matrix passes on those versions.

## Public API

The documented top-level API, `enterpipelite.resources`, `enterpipelite.security`, provider base
classes, operation/context records used by the plugin templates, entry-point group names, response
envelope fields, and documented error codes are treated as public. Other implementation modules
may change before stable 1.0.

## Versioning and deprecation

The project follows Semantic Versioning after stable `1.0.0`. During the Alpha period, breaking
changes may occur in prereleases and will be recorded in `CHANGELOG.md`. Alpha prereleases may
remove deprecated compatibility paths between prerelease builds when the changelog and migration
documentation identify the change. Once stable, deprecated APIs will normally remain for at least
one minor release and emit `DeprecationWarning` before removal in the next allowed major release.

## Installation and extras

Use `pip install --pre enterpipelite` for prereleases. Optional extras keep heavyweight drivers
out of the base installation. The aliases `jwt`, `auth`, and `security` intentionally install the
same JWT verification dependency during the 1.x compatibility period.

## Production guidance

Use external Redis-backed implementations when limits or caches must be shared across workers.
Configure finite timeouts, TLS for outbound HTTP/Redis/Kafka where available, and disposable
service accounts with least privilege. Do not use integration-test DSNs against shared systems.

## Release gates

A release candidate must pass lint, format, strict typing, tests on every declared Python version,
template builds, wheel/sdist validation, clean artifact installation, dependency audit, and
network-free example/OpenAPI checks. A Git tag must match package metadata and the changelog.
