# Contributing to EnterPipeLite

## Development setup

```bash
python -m pip install -e ".[dev,all]"
```

## Required checks

```bash
python -m ruff check .
python -m ruff format --check .
python -m mypy enterpipelite
python -m pytest --ignore=tests/integration
python -m build
```

Changes to public behavior require tests and a changelog entry. Documentation changes must keep
matching files under `docs/en` and `docs/fa`; examples must be import-safe and must not contain
usable secrets or perform network access during import or OpenAPI generation.

Use environment-variable references for credentials. Optional integration imports must remain
lazy. Provider changes should include lifecycle, configuration, error, and OpenAPI coverage.

Pull requests should be focused, explain compatibility impact, list verification performed, and
avoid generated artifacts. Do not use production databases for integration tests.
