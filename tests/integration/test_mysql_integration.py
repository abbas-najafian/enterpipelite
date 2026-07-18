from __future__ import annotations

import os

import pytest

from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.mysql import MySQLProvider

pytestmark = pytest.mark.skipif(
    not os.getenv("ENTERPIPE_TEST_MYSQL_DSN"),
    reason="ENTERPIPE_TEST_MYSQL_DSN is not set",
)

CREATE_TABLE_SQL = (
    "CREATE TABLE enterpipe_products (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100))"
)


@pytest.mark.asyncio
async def test_mysql_crud_integration(monkeypatch) -> None:
    monkeypatch.setenv("MYSQL_TEST_DSN", os.environ["ENTERPIPE_TEST_MYSQL_DSN"])
    provider = MySQLProvider("mysql", dsn_env="MYSQL_TEST_DSN")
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
