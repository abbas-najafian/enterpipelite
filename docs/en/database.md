# Database providers

EnterPipeLite supports database integrations through named resource providers. Endpoint decorators reference provider names and parameter mappings; real DSNs and credentials stay in `.env` or environment variables.

## Install extras

```bash
python -m pip install -e .[postgres]
python -m pip install -e .[mysql]
python -m pip install -e .[mssql]
```

## Define the provider in the unified resources block

All integrations use the same app-level structure. The key is the resource name, `type` selects the provider, and the remaining fields are provider-specific:

```python
from enterpipelite import EnterPipeApp

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {"type": "postgres", "dsn_env": "ENTERPIPE_POSTGRES_DSN"}
        }
    }
).build()
```

## Parameterized operation

Use `:name` placeholders in SQL. EnterPipeLite compiles them to the driver-specific parameter style and passes values separately.

```python
from enterpipelite import get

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
```

If the handler does not accept the operation result name, EnterPipeLite returns the operation result directly in the normalized response envelope.

## Query files and TOML statement catalogs

For one query per file, use a UTF-8 `.sql` file and set only `statement_file`; `.sql` files do not accept `statement_name`. For a shared catalog, use a `.toml` file and select one entry with both `statement_file` and `statement_name`.

For reusable query files, configure a fixed `statement_root` on the database resource. Derive the root from `__file__`, not the process working directory:

```python
from pathlib import Path

STATEMENT_ROOT = Path(__file__).resolve().parent / "queries"

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {
                "type": "postgres",
                "dsn_env": "ENTERPIPE_POSTGRES_DSN",
                "statement_root": str(STATEMENT_ROOT),
            }
        }
    }
).build()
```

A catalog is a TOML file with one `[statements]` table:

```toml
[statements]
get_product = "SELECT id, name FROM products WHERE id = :product_id"
```

Reference it from the decorator:

```python
"params": {
    "statement_file": "products.toml",
    "statement_name": "get_product",
    "parameters": {"product_id": "product_id"},
    "fetch": "one",
}
```

Catalog files are UTF-8, statement values must be non-empty strings, and duplicate TOML keys are invalid. `statement_file` must be a relative path contained by `statement_root`; absolute paths and traversal outside the root are rejected. The root is canonicalized when the provider is created, and files are read through one opened handle to avoid pathname swaps during reload. Both `statement_file` and `statement_name` are configuration, never request input. Do not provide inline `statement` together with catalog fields.

Deploy `statement_root` as trusted, read-only content. Cache freshness uses file identity, size, and timestamps so unchanged files are not reread on every request. A privileged writer that deliberately preserves all metadata can therefore require an explicit `provider.invalidate_statement_cache()` call (or `invalidate_statement_cache("relative/path.sql")`) after deployment.

Catalogs are cached by resolved path and file metadata (including modification and change timestamps). A changed file is reloaded on a later operation; malformed or missing files fail the operation rather than silently using a stale statement. This reload behavior is intended for controlled deployments and development, not for making query files writable by API clients. Package query catalogs as application data and deploy them read-only.

## Fetch modes

- `many`: list of rows
- `one`: one row or `null`
- `value`: a single scalar value
- `none`: command status or affected row metadata

## Integration tests

Real database tests are optional and skip unless these environment variables are set:

- `ENTERPIPE_TEST_POSTGRES_DSN`
- `ENTERPIPE_TEST_MYSQL_DSN`
- `ENTERPIPE_TEST_MSSQL_DSN`
