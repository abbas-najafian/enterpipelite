from __future__ import annotations

import importlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError

from .base import ResourceOperation
from .database import DatabaseProvider
from .sql_utils import compile_named_parameters, jsonable, rows_to_dicts


class PostgresProvider(DatabaseProvider):
    """PostgreSQL provider implemented with asyncpg connection pooling."""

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
            database_type="postgres",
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
            asyncpg = importlib.import_module("asyncpg")
        except ImportError as exc:
            raise ResourceConfigurationError(
                "Install enterpipelite[postgres] to use PostgresProvider",
                details={"resource": self.name},
            ) from exc
        self._pool = await asyncpg.create_pool(
            dsn=self.dsn(),
            min_size=self.pool_min_size,
            max_size=self.pool_max_size,
            command_timeout=self.timeout_seconds,
        )

    async def close(self) -> None:
        if self._pool is not None and self._owns_pool:
            await self._pool.close()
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
            raise ResourceConfigurationError("PostgreSQL pool is not configured")

        statement = self.operation_statement(operation)
        compiled = compile_named_parameters(statement, params, style="postgres")
        fetch = self.fetch_mode(operation)
        timeout = self.timeout_for(operation)

        try:
            async with self._pool.acquire() as connection:
                if fetch == "none":
                    status = await connection.execute(
                        compiled.statement,
                        *compiled.values,
                        timeout=timeout,
                    )
                    return {"status": status}
                if fetch == "one":
                    row = await connection.fetchrow(
                        compiled.statement,
                        *compiled.values,
                        timeout=timeout,
                    )
                    return None if row is None else dict(row)
                if fetch == "value":
                    return jsonable(
                        await connection.fetchval(
                            compiled.statement,
                            *compiled.values,
                            timeout=timeout,
                        )
                    )
                rows = await connection.fetch(
                    compiled.statement,
                    *compiled.values,
                    timeout=timeout,
                )
                return rows_to_dicts(rows)
        except ResourceConfigurationError:
            raise
        except Exception as exc:
            raise ResourceError(
                "PostgreSQL operation failed",
                details={"resource": self.name, "action": operation.action},
            ) from exc


def create_provider(name: str, config: Mapping[str, Any]) -> PostgresProvider:
    return PostgresProvider(
        name,
        dsn_env=str(config["dsn_env"]),
        pool_min_size=int(config.get("pool_min_size", 1)),
        pool_max_size=int(config.get("pool_max_size", 10)),
        timeout_seconds=float(config.get("timeout_seconds", config.get("timeout", 30.0))),
        statement_root=config.get("statement_root"),
    )


plugin = create_provider
