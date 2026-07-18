from __future__ import annotations

from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.database import DatabaseOperation
from enterpipelite.resources.mssql import SQLServerProvider, create_provider


class CursorContext:
    def __init__(self, cursor: FakeSQLServerCursor) -> None:
        self.cursor = cursor

    async def __aenter__(self) -> FakeSQLServerCursor:
        return self.cursor

    async def __aexit__(self, *args: object) -> None:
        return None


class ConnectionContext:
    def __init__(self, connection: FakeSQLServerConnection) -> None:
        self.connection = connection

    async def __aenter__(self) -> FakeSQLServerConnection:
        return self.connection

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSQLServerCursor:
    rowcount = 1
    description = [("id",), ("name",)]

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def execute(self, statement: str, values: tuple[Any, ...]) -> None:
        self.calls.append((statement, values))

    async def fetchone(self) -> tuple[int, str]:
        return (1, "Book")

    async def fetchall(self) -> list[tuple[int, str]]:
        return [(1, "Book")]


class FakeSQLServerConnection:
    def __init__(self, cursor: FakeSQLServerCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> CursorContext:
        return CursorContext(self._cursor)


class FakeSQLServerPool:
    def __init__(self, connection: FakeSQLServerConnection) -> None:
        self.connection = connection
        self.closed = False

    def acquire(self) -> ConnectionContext:
        return ConnectionContext(self.connection)

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


@pytest.mark.asyncio
async def test_mssql_provider_uses_qmark_parameters() -> None:
    cursor = FakeSQLServerCursor()
    provider = SQLServerProvider(
        "main", dsn_env="MSSQL_DSN", pool=FakeSQLServerPool(FakeSQLServerConnection(cursor))
    )

    result = await provider.execute(
        ResourceOperation(
            action="select",
            params={"statement": "SELECT * FROM products WHERE id = :id", "fetch": "many"},
        ),
        {"id": 1},
    )

    assert result == [{"id": 1, "name": "Book"}]
    assert cursor.calls == [("SELECT * FROM products WHERE id = ?", (1,))]


def test_mssql_factory_threads_statement_root(tmp_path) -> None:
    provider = create_provider(
        "main",
        {"dsn_env": "MSSQL_DSN", "statement_root": str(tmp_path)},
    )

    assert provider.statement_root == tmp_path


@pytest.mark.asyncio
async def test_mssql_provider_executes_database_operation_statement_field() -> None:
    cursor = FakeSQLServerCursor()
    provider = SQLServerProvider(
        "main", dsn_env="MSSQL_DSN", pool=FakeSQLServerPool(FakeSQLServerConnection(cursor))
    )

    await provider.execute(
        DatabaseOperation(
            action="select",
            statement="SELECT * FROM products WHERE id = :id",
            params={"fetch": "many"},
        ),
        {"id": 1},
    )

    assert cursor.calls == [("SELECT * FROM products WHERE id = ?", (1,))]


@pytest.mark.asyncio
async def test_mssql_provider_wraps_errors() -> None:
    class BrokenCursor(FakeSQLServerCursor):
        async def execute(self, statement: str, values: tuple[Any, ...]) -> None:
            raise RuntimeError("driver failed")

    provider = SQLServerProvider(
        "main",
        dsn_env="MSSQL_DSN",
        pool=FakeSQLServerPool(FakeSQLServerConnection(BrokenCursor())),
    )

    with pytest.raises(ResourceError):
        await provider.execute(
            ResourceOperation(action="select", params={"statement": "SELECT :id"}), {"id": 1}
        )


@pytest.mark.asyncio
async def test_mssql_provider_supports_none_one_and_value_fetches() -> None:
    cursor = FakeSQLServerCursor()
    provider = SQLServerProvider(
        "main", dsn_env="MSSQL_DSN", pool=FakeSQLServerPool(FakeSQLServerConnection(cursor))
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
async def test_mssql_provider_handles_empty_one_and_value_rows() -> None:
    class EmptyCursor(FakeSQLServerCursor):
        async def fetchone(self) -> None:
            return None

    provider = SQLServerProvider(
        "main",
        dsn_env="MSSQL_DSN",
        pool=FakeSQLServerPool(FakeSQLServerConnection(EmptyCursor())),
    )

    assert (
        await provider.execute(
            ResourceOperation(action="select", params={"statement": "SELECT 1", "fetch": "one"}),
            {},
        )
        is None
    )
    assert (
        await provider.execute(
            ResourceOperation(action="select", params={"statement": "SELECT 1", "fetch": "value"}),
            {},
        )
        is None
    )


@pytest.mark.asyncio
async def test_mssql_provider_connects_and_closes_owned_pool(monkeypatch) -> None:
    pool = FakeSQLServerPool(FakeSQLServerConnection(FakeSQLServerCursor()))

    class FakeDriver:
        async def create_pool(self, **kwargs: Any) -> FakeSQLServerPool:
            assert kwargs["dsn"] == "Driver=Fake;Server=db"
            assert kwargs["minsize"] == 1
            assert kwargs["maxsize"] == 10
            assert kwargs["autocommit"] is True
            return pool

    monkeypatch.setenv("MSSQL_DSN", "Driver=Fake;Server=db")
    monkeypatch.setattr(
        "enterpipelite.resources.mssql.importlib.import_module", lambda name: FakeDriver()
    )
    provider = SQLServerProvider("main", dsn_env="MSSQL_DSN")

    await provider.connect()
    await provider.connect()
    await provider.close()

    assert pool.closed is True
    assert provider.is_connected is False
