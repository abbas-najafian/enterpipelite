# EnterPipeLite Resource Provider Template

Use this standalone template to create an external datasource/resource plugin.

## Layout

```text
src/example_provider/
  __init__.py
  provider.py
  py.typed
tests/
pyproject.toml
```

## Build and test

```bash
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check src tests
python -m build
```

Subclass `enterpipelite.resources.ResourceProvider`, keep optional dependencies lazy, and expose a
`create_provider(name, config)` factory. Secrets and connection credentials must be referenced by
environment-variable names rather than embedded in plugin configuration.

The template publishes the non-built-in entry-point type `resource_example`:

```toml
[project.entry-points."enterpipelite.resource_providers"]
resource_example = "example_provider.provider:plugin"
```

Before publishing, rename the distribution, package, and entry-point type together. External
plugins cannot use protected built-in types such as `http`, `postgres`, `redis`, or `kafka`.
