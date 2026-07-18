from __future__ import annotations

import os

import pytest

from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.postgres import PostgresProvider

pytestmark = pytest.mark.skipif(
    not os.getenv("ENTERPIPE_TEST_POSTGRES_DSN"),
    reason="ENTERPIPE_TEST_POSTGRES_DSN is not set",
)

CREATE_TABLE_SQL = "CREATE TABLE enterpipe_products (id serial PRIMARY KEY, name text)"
INSERT_PRODUCT_SQL = "INSERT INTO enterpipe_products (name) VALUES (:name) RETURNING id, name"


@pytest.mark.asyncio
async def test_postgres_crud_integration(monkeypatch) -> None:
    monkeypatch.setenv("PG_TEST_DSN", os.environ["ENTERPIPE_TEST_POSTGRES_DSN"])
    provider = PostgresProvider("pg", dsn_env="PG_TEST_DSN")
    await provider.connect()
    try:
        await provider.execute(
            ResourceOperation(
                action="delete",
                params={"statement": "DROP TABLE IF EXISTS enterpipe_products", "fetch": "none"},
            ),
            {},
        )
        await provider.execute(
            ResourceOperation(
                action="insert",
                params={"statement": CREATE_TABLE_SQL, "fetch": "none"},
            ),
            {},
        )
        product = await provider.execute(
            ResourceOperation(
                action="insert",
                params={"statement": INSERT_PRODUCT_SQL, "fetch": "one"},
            ),
            {"name": "Book"},
        )
        assert product["name"] == "Book"
    finally:
        await provider.close()
