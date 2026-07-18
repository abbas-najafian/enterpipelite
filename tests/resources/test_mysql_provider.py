from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.database import DatabaseOperation
from enterpipelite.resources.mysql import MySQLProvider, create_provider


class CursorContext:
    def __init__(self, cursor: FakeMySQLCursor) -> None:
        self.cursor = cursor

    async def __aenter__(self) -> FakeMySQLCursor:
        return self.cursor

    async def __aexit__(self, *args: object) -> None:
        return None


class ConnectionContext:
    def __init__(self, connection: FakeMySQLConnection) -> None:
        self.connection = connection

    async def __aenter__(self) -> FakeMySQLConnection:
        return self.connection

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeMySQLCursor:
    rowcount = 1

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def execute(self, statement: str, values: tuple[Any, ...]) -> None:
        self.calls.append((statement, values))

    async def fetchone(self) -> Mapping[str, Any]:
        return {"id": 1, "name": "Book"}

    async def fetchall(self) -> list[Mapping[str, Any]]:
        return [{"id": 1, "name": "Book"}]


class FakeMySQLConnection:
    def __init__(self, cursor: FakeMySQLCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> CursorContext:
        return CursorContext(self._cursor)


class FakeMySQLPool:
    def __init__(self, connection: FakeMySQLConnection) -> None:
        self.connection = connection
        self.closed = False

    def acquire(self) -> ConnectionContext:
        return ConnectionContext(self.connection)

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


@pytest.mark.asyncio
async def test_mysql_provider_uses_percent_s_parameters() -> None:
    cursor = FakeMySQLCursor()
    provider = MySQLProvider(
        "main", dsn_env="MYSQL_DSN", pool=FakeMySQLPool(FakeMySQLConnection(cursor))
    )

    result = await provider.execute(
        ResourceOperation(
            action="select",
            params={"statement": "SELECT * FROM products WHERE id = :id", "fetch": "many"},
        ),
        {"id": 1},
    )

    assert result == [{"id": 1, "name": "Book"}]
    assert cursor.calls == [("SELECT * FROM products WHERE id = %s", (1,))]


def test_mysql_factory_threads_statement_root(tmp_path) -> None:
    provider = create_provider(
        "main",
        {"dsn_env": "MYSQL_DSN", "statement_root": str(tmp_path)},
    )

    assert provider.statement_root == tmp_path


@pytest.mark.asyncio
async def test_mysql_provider_executes_database_operation_statement_field() -> None:
    cursor = FakeMySQLCursor()
    provider = MySQLProvider(
        "main", dsn_env="MYSQL_DSN", pool=FakeMySQLPool(FakeMySQLConnection(cursor))
    )

    await provider.execute(
        DatabaseOperation(
            action="select",
            statement="SELECT * FROM products WHERE id = :id",
            params={"fetch": "many"},
        ),
        {"id": 1},
    )

    assert cursor.calls == [("SELECT * FROM products WHERE id = %s", (1,))]


@pytest.mark.asyncio
async def test_mysql_provider_wraps_errors() -> None:
    class BrokenCursor(FakeMySQLCursor):
        async def execute(self, statement: str, values: tuple[Any, ...]) -> None:
            raise RuntimeError("driver failed")

    provider = MySQLProvider(
        "main",
        dsn_env="MYSQL_DSN",
        pool=FakeMySQLPool(FakeMySQLConnection(BrokenCursor())),
    )

    with pytest.raises(ResourceError):
        await provider.execute(
            ResourceOperation(action="select", params={"statement": "SELECT :id"}), {"id": 1}
        )


@pytest.mark.asyncio
async def test_mysql_provider_supports_none_one_and_value_fetches() -> None:
    cursor = FakeMySQLCursor()
    provider = MySQLProvider(
        "main", dsn_env="MYSQL_DSN", pool=FakeMySQLPool(FakeMySQLConnection(cursor))
    )

    none = await provider.execute(
        ResourceOperation(
            action="update", params={"statement": "UPDATE products", "fetch": "none"}
        ),
        {},
    )
    one = await provider.execute(
        ResourceOperation(action="select", params={"statement": "SELECT 1", "fetch": "one"}),
        {},
    )
    value = await provider.execute(
        ResourceOperation(action="select", params={"statement": "SELECT 1", "fetch": "value"}),
        {},
    )

    assert none == {"rowcount": 1}
    assert one == {"id": 1, "name": "Book"}
    assert value == 1


@pytest.mark.asyncio
async def test_mysql_value_fetch_handles_empty_and_sequence_rows() -> None:
    class ValueCursor(FakeMySQLCursor):
        def __init__(self, rows: list[object]) -> None:
            super().__init__()
            self.rows = rows

        async def fetchone(self) -> object:
            return self.rows.pop(0)

    cursor = ValueCursor([None, (7,)])
    provider = MySQLProvider(
        "main", dsn_env="MYSQL_DSN", pool=FakeMySQLPool(FakeMySQLConnection(cursor))
    )
    operation = ResourceOperation(
        action="select", params={"statement": "SELECT 1", "fetch": "value"}
    )

    assert await provider.execute(operation, {}) is None
    assert await provider.execute(operation, {}) == 7


@pytest.mark.asyncio
async def test_mysql_provider_connects_and_closes_owned_pool(monkeypatch) -> None:
    cursor = FakeMySQLCursor()
    pool = FakeMySQLPool(FakeMySQLConnection(cursor))

    class FakeDriver:
        DictCursor = object()

        async def create_pool(self, **kwargs: Any) -> FakeMySQLPool:
            assert kwargs["host"] == "db.example"
            assert kwargs["port"] == 3307
            assert kwargs["user"] == "test user"
            assert kwargs["password"] == "secret"
            assert kwargs["db"] == "catalog"
            return pool

    monkeypatch.setenv("MYSQL_DSN", "mysql://test%20user:secret@db.example:3307/catalog")
    monkeypatch.setattr(
        "enterpipelite.resources.mysql.importlib.import_module", lambda name: FakeDriver()
    )
    provider = MySQLProvider("main", dsn_env="MYSQL_DSN")

    await provider.connect()
    await provider.connect()
    await provider.close()

    assert pool.closed is True
    assert provider.is_connected is False
