from __future__ import annotations

import importlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError

from .base import ResourceOperation
from .database import DatabaseProvider
from .sql_utils import compile_named_parameters, jsonable, rows_to_dicts


class MySQLProvider(DatabaseProvider):
    """MySQL provider implemented with aiomysql connection pooling."""

    def __init__(
        self,
        name: str,
        *,
        dsn_env: str,
        pool_min_size: int = 1,
        pool_max_size: int = 10,
        timeout_seconds: float = 30.0,
        statement_root: str | Path | None = None,
        pool: Any | None = None,
    ) -> None:
        super().__init__(
            name,
            database_type="mysql",
            dsn_env=dsn_env,
            pool_min_size=pool_min_size,
            pool_max_size=pool_max_size,
            timeout_seconds=timeout_seconds,
            statement_root=statement_root,
        )
        self._pool = pool
        self._owns_pool = pool is None
        if pool is not None:
            self._connected = True

    async def connect(self) -> None:
        if self._pool is not None:
            return
        try:
            aiomysql = importlib.import_module("aiomysql")
        except ImportError as exc:
            raise ResourceConfigurationError(
                "Install enterpipelite[mysql] to use MySQLProvider",
                details={"resource": self.name},
            ) from exc
        dsn = urlparse(self.dsn())
        self._pool = await aiomysql.create_pool(
            host=dsn.hostname or "localhost",
            port=dsn.port or 3306,
            user=unquote(dsn.username or ""),
            password=unquote(dsn.password or ""),
            db=unquote(dsn.path.lstrip("/")),
            minsize=self.pool_min_size,
            maxsize=self.pool_max_size,
            autocommit=True,
            cursorclass=aiomysql.DictCursor,
        )

    async def close(self) -> None:
        if self._pool is not None and self._owns_pool:
            self._pool.close()
            await self._pool.wait_closed()
        self._pool = None
        self.mark_disconnected()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        if self._pool is None:
            raise ResourceConfigurationError("MySQL pool is not configured")

        statement = self.operation_statement(operation)
        compiled = compile_named_parameters(statement, params, style="format")
        fetch = self.fetch_mode(operation)
        try:
            async with self._pool.acquire() as connection, connection.cursor() as cursor:
                await cursor.execute(compiled.statement, compiled.values)
                if fetch == "none":
                    return {"rowcount": cursor.rowcount}
                if fetch == "one":
                    return jsonable(await cursor.fetchone())
                if fetch == "value":
                    row = await cursor.fetchone()
                    if not row:
                        return None
                    if isinstance(row, Mapping):
                        return jsonable(next(iter(row.values())))
                    return jsonable(row[0])
                rows = await cursor.fetchall()
                return rows_to_dicts(rows)
        except ResourceConfigurationError:
            raise
        except Exception as exc:
            raise ResourceError(
                "MySQL operation failed",
                details={"resource": self.name, "action": operation.action},
            ) from exc


def create_provider(name: str, config: Mapping[str, Any]) -> MySQLProvider:
    return MySQLProvider(
        name,
        dsn_env=str(config["dsn_env"]),
        pool_min_size=int(config.get("pool_min_size", 1)),
        pool_max_size=int(config.get("pool_max_size", 10)),
        timeout_seconds=float(config.get("timeout_seconds", config.get("timeout", 30.0))),
        statement_root=config.get("statement_root"),
    )


plugin = create_provider
