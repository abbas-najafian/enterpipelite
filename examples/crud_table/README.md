# CRUD table example

This example shows CRUD-style endpoints with decorator-declared database operations and a shared TOML statement catalog. PostgreSQL, MySQL, and SQL Server providers are optional extras; install only the provider you need.

```bash
python -m pip install -e .[postgres]
```

Real credentials stay in `.env` or deployment environment variables. The code references only the env-var name `ENTERPIPE_POSTGRES_DSN`.

`app.py` derives the catalog root from its own location, so the example works regardless of the process working directory:

```python
from pathlib import Path

STATEMENT_ROOT = Path(__file__).resolve().parent
RESOURCE_CONFIG = {
    "resources": {
        "main_db": {
            "type": "postgres",
            "dsn_env": "ENTERPIPE_POSTGRES_DSN",
            "statement_root": str(STATEMENT_ROOT),
        }
    }
}
```

Each operation selects a statement from `statements.toml` instead of embedding SQL in the decorator:

```python
@get(
    "/products/{product_id}",
    operations=[{
        "resource": "main_db",
        "action": "select",
        "params": {
            "statement_file": "statements.toml",
            "statement_name": "get_product",
            "parameters": {"product_id": "product_id"},
            "fetch": "one",
        },
    }],
)
async def get_product(product_id: int):
    return None
```

The catalog uses a single `[statements]` table:

```toml
[statements]
get_product = "SELECT id, name, price FROM products WHERE id = :product_id"
```

Driver providers use connection pooling and compile shared `:name` SQL placeholders into driver-specific parameter binding. Catalog paths must remain under `statement_root`; do not derive statement file or statement names from request input, and never interpolate endpoint input into SQL.
