from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.database import DatabaseOperation
from enterpipelite.resources.postgres import PostgresProvider, create_provider


class AcquireContext:
    def __init__(self, connection: FakePostgresConnection) -> None:
        self.connection = connection

    async def __aenter__(self) -> FakePostgresConnection:
        return self.connection

    async def __aexit__(self, *args: object) -> None:
        return None


class FakePostgresPool:
    def __init__(self, connection: FakePostgresConnection) -> None:
        self.connection = connection
        self.closed = False

    def acquire(self) -> AcquireContext:
        return AcquireContext(self.connection)

    async def close(self) -> None:
        self.closed = True


class FakePostgresConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...], float | None]] = []

    async def fetch(
        self, statement: str, *values: Any, timeout: float | None = None
    ) -> list[Mapping[str, Any]]:
        self.calls.append(("fetch", statement, values, timeout))
        return [{"id": values[0], "name": "Book"}]

    async def fetchrow(
        self, statement: str, *values: Any, timeout: float | None = None
    ) -> Mapping[str, Any]:
        self.calls.append(("fetchrow", statement, values, timeout))
        return {"id": values[0]}

    async def fetchval(self, statement: str, *values: Any, timeout: float | None = None) -> Any:
        self.calls.append(("fetchval", statement, values, timeout))
        return values[0]

    async def execute(self, statement: str, *values: Any, timeout: float | None = None) -> str:
        self.calls.append(("execute", statement, values, timeout))
        return "UPDATE 1"


@pytest.mark.asyncio
async def test_postgres_provider_selects_with_parameter_binding() -> None:
    connection = FakePostgresConnection()
    provider = PostgresProvider("main", dsn_env="PG_DSN", pool=FakePostgresPool(connection))

    result = await provider.execute(
        ResourceOperation(
            action="select",
            params={"statement": "SELECT * FROM products WHERE id = :id", "fetch": "many"},
            timeout_seconds=5,
        ),
        {"id": 1},
    )

    assert result == [{"id": 1, "name": "Book"}]
    assert connection.calls == [("fetch", "SELECT * FROM products WHERE id = $1", (1,), 5)]


@pytest.mark.asyncio
async def test_postgres_provider_supports_fetch_modes() -> None:
    connection = FakePostgresConnection()
    provider = PostgresProvider("main", dsn_env="PG_DSN", pool=FakePostgresPool(connection))

    one = await provider.execute(
        ResourceOperation(action="select", params={"statement": "SELECT :id", "fetch": "one"}),
        {"id": 1},
    )
    value = await provider.execute(
        ResourceOperation(action="function", params={"statement": "SELECT :id", "fetch": "value"}),
        {"id": 2},
    )
    none = await provider.execute(
        ResourceOperation(action="update", params={"statement": "UPDATE x SET id = :id"}),
        {"id": 3},
    )

    assert one == {"id": 1}
    assert value == 2
    assert none == {"status": "UPDATE 1"}


@pytest.mark.asyncio
async def test_postgres_provider_executes_database_operation_statement_field() -> None:
    connection = FakePostgresConnection()
    provider = PostgresProvider("main", dsn_env="PG_DSN", pool=FakePostgresPool(connection))

    await provider.execute(
        DatabaseOperation(
            action="select",
            statement="SELECT * FROM products WHERE id = :id",
            params={"fetch": "many"},
        ),
        {"id": 1},
    )

    assert connection.calls == [("fetch", "SELECT * FROM products WHERE id = $1", (1,), 30.0)]


def test_postgres_factory_threads_statement_root(tmp_path) -> None:
    provider = create_provider(
        "main",
        {"dsn_env": "PG_DSN", "statement_root": str(tmp_path)},
    )

    assert provider.statement_root == tmp_path


def test_postgres_provider_missing_dsn_is_configuration_error(monkeypatch) -> None:
    monkeypatch.delenv("PG_DSN", raising=False)
    provider = PostgresProvider("main", dsn_env="PG_DSN")

    with pytest.raises(ResourceConfigurationError):
        provider.dsn()


@pytest.mark.asyncio
async def test_postgres_provider_wraps_driver_errors() -> None:
    class BrokenConnection(FakePostgresConnection):
        async def fetch(
            self, statement: str, *values: Any, timeout: float | None = None
        ) -> list[Mapping[str, Any]]:
            raise RuntimeError("driver failed")

    provider = PostgresProvider("main", dsn_env="PG_DSN", pool=FakePostgresPool(BrokenConnection()))

    with pytest.raises(ResourceError):
        await provider.execute(
            ResourceOperation(action="select", params={"statement": "SELECT :id"}),
            {"id": 1},
        )


@pytest.mark.asyncio
async def test_postgres_provider_handles_empty_fetchrow() -> None:
    class EmptyConnection(FakePostgresConnection):
        async def fetchrow(
            self, statement: str, *values: Any, timeout: float | None = None
        ) -> None:
            return None

    provider = PostgresProvider("main", dsn_env="PG_DSN", pool=FakePostgresPool(EmptyConnection()))

    result = await provider.execute(
        ResourceOperation(action="select", params={"statement": "SELECT 1", "fetch": "one"}),
        {},
    )

    assert result is None


@pytest.mark.asyncio
async def test_postgres_provider_connects_and_closes_owned_pool(monkeypatch) -> None:
    pool = FakePostgresPool(FakePostgresConnection())

    class FakeDriver:
        async def create_pool(self, **kwargs: Any) -> FakePostgresPool:
            assert kwargs == {
                "dsn": "postgresql://db/catalog",
                "min_size": 1,
                "max_size": 10,
                "command_timeout": 30.0,
            }
            return pool

    monkeypatch.setenv("PG_DSN", "postgresql://db/catalog")
    monkeypatch.setattr(
        "enterpipelite.resources.postgres.importlib.import_module", lambda name: FakeDriver()
    )
    provider = PostgresProvider("main", dsn_env="PG_DSN")

    await provider.connect()
    await provider.connect()
    await provider.close()

    assert pool.closed is True
    assert provider.is_connected is False
