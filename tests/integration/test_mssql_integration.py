from __future__ import annotations

import os

import pytest

from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.mssql import SQLServerProvider

pytestmark = pytest.mark.skipif(
    not os.getenv("ENTERPIPE_TEST_MSSQL_DSN"),
    reason="ENTERPIPE_TEST_MSSQL_DSN is not set",
)

DROP_TABLE_SQL = "IF OBJECT_ID('enterpipe_products', 'U') IS NOT NULL DROP TABLE enterpipe_products"
CREATE_TABLE_SQL = (
    "CREATE TABLE enterpipe_products (id INT IDENTITY PRIMARY KEY, name NVARCHAR(100))"
)


@pytest.mark.asyncio
async def test_mssql_crud_integration(monkeypatch) -> None:
    monkeypatch.setenv("MSSQL_TEST_DSN", os.environ["ENTERPIPE_TEST_MSSQL_DSN"])
    provider = SQLServerProvider("mssql", dsn_env="MSSQL_TEST_DSN")
    await provider.connect()
    try:
        await provider.execute(
            ResourceOperation(
                action="delete",
                params={"statement": DROP_TABLE_SQL, "fetch": "none"},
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
        await provider.execute(
            ResourceOperation(
                action="insert",
                params={
                    "statement": "INSERT INTO enterpipe_products (name) VALUES (:name)",
                    "fetch": "none",
                },
            ),
            {"name": "Book"},
        )
        products = await provider.execute(
            ResourceOperation(
                action="select",
                params={
                    "statement": "SELECT name FROM enterpipe_products WHERE name = :name",
                    "fetch": "many",
                },
            ),
            {"name": "Book"},
        )
        assert products[0]["name"] == "Book"
    finally:
        await provider.close()
