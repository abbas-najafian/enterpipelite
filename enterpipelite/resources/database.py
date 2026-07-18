from __future__ import annotations

import os
import threading
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeAlias, cast

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError

from .base import ResourceOperation, ResourceProvider

DatabaseAction = Literal["select", "insert", "update", "delete", "function", "stored_procedure"]
FetchMode = Literal["none", "one", "many", "value"]
_FileSignature: TypeAlias = tuple[int, int, int, int]
_StatementFileValue: TypeAlias = str | dict[str, str]
_STABLE_READ_ATTEMPTS = 3


@dataclass(frozen=True)
class DatabaseOperation(ResourceOperation):
    action: DatabaseAction
    statement: str | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    statement_file: str | None = None
    statement_name: str | None = None


@dataclass(frozen=True)
class _StatementCacheEntry:
    signature: _FileSignature
    value: _StatementFileValue


class DatabaseProvider(ResourceProvider):
    """Base class for database plugins with pooling and timeout contracts."""

    def __init__(
        self,
        name: str,
        *,
        database_type: str,
        dsn_env: str,
        pool_min_size: int = 1,
        pool_max_size: int = 10,
        timeout_seconds: float = 30.0,
        statement_root: str | Path | None = None,
    ) -> None:
        super().__init__(name)
        self.database_type = database_type
        self.dsn_env = dsn_env
        self.pool_min_size = pool_min_size
        self.pool_max_size = pool_max_size
        self.timeout_seconds = timeout_seconds
        self.statement_root = self._canonical_statement_root(statement_root)
        self._statement_cache: dict[Path, _StatementCacheEntry] = {}
        self._statement_cache_lock = threading.Lock()

    def _canonical_statement_root(self, value: str | Path | None) -> Path | None:
        if value is None:
            return None
        configured_root = Path(value).expanduser()
        try:
            root = configured_root.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ResourceConfigurationError(
                "Database statement_root cannot be resolved",
                details={"resource": self.name, "statement_root": str(configured_root)},
            ) from exc
        if not root.is_dir():
            raise ResourceConfigurationError(
                "Database statement_root must be a directory",
                details={"resource": self.name, "statement_root": str(root)},
            )
        return root

    def dsn(self) -> str:
        value = os.getenv(self.dsn_env)
        if not value:
            raise ResourceConfigurationError(
                "Database DSN environment variable is not set",
                details={"resource": self.name, "dsn_env": self.dsn_env},
            )
        return value

    def validate_operation(self, operation: ResourceOperation) -> None:
        self.operation_statement(operation)

    def operation_statement(self, operation: ResourceOperation) -> str:
        statement = self._operation_value(operation, "statement")
        statement_file = self._operation_value(operation, "statement_file")
        statement_name = self._operation_value(operation, "statement_name")

        if statement is not None and statement_file is not None:
            raise self._statement_error(
                "Database operation cannot define both statement and statement_file",
                operation,
            )
        if statement is not None:
            return self._validated_statement(statement, operation, source="inline")
        if statement_file is None:
            if statement_name is not None:
                raise self._statement_error(
                    "Database operation statement_name requires statement_file",
                    operation,
                )
            raise self._statement_error("Database operation requires a statement", operation)

        path = self._resolve_statement_path(statement_file, operation)
        suffix = path.suffix.lower()
        if suffix == ".sql":
            if statement_name is not None:
                raise self._statement_error(
                    "SQL statement files do not accept statement_name",
                    operation,
                    path=path,
                )
            value = self._load_statement_file(path, operation)
            if not isinstance(value, str):  # pragma: no cover - cache invariant
                raise self._statement_error(
                    "Invalid SQL statement cache entry", operation, path=path
                )
            return value
        if suffix == ".toml":
            if statement_name is None:
                raise self._statement_error(
                    "TOML statement files require statement_name",
                    operation,
                    path=path,
                )
            name = self._validated_name(statement_name, operation, path)
            value = self._load_statement_file(path, operation)
            if not isinstance(value, dict):  # pragma: no cover - cache invariant
                raise self._statement_error(
                    "Invalid TOML statement cache entry", operation, path=path
                )
            try:
                return value[name]
            except KeyError as exc:
                raise self._statement_error(
                    "TOML statement_name was not found",
                    operation,
                    path=path,
                    statement_name=name,
                ) from exc
        raise self._statement_error(
            "Database statement_file must use a .sql or .toml extension",
            operation,
            path=path,
        )

    def _operation_value(self, operation: ResourceOperation, name: str) -> Any:
        params_value = operation.params.get(name)
        if not isinstance(operation, DatabaseOperation):
            return params_value
        field_value = getattr(operation, name)
        if field_value is None:
            return params_value
        if params_value is not None and params_value != field_value:
            raise self._statement_error(
                f"Database operation has conflicting {name} values",
                operation,
            )
        return field_value

    def _resolve_statement_path(self, value: Any, operation: ResourceOperation) -> Path:
        raw_path = self._validated_text(value, "statement_file", operation)
        relative_path = Path(raw_path)
        if relative_path.is_absolute():
            raise self._statement_error(
                "Database statement_file must be relative to statement_root",
                operation,
            )
        if self.statement_root is None:
            raise self._statement_error(
                "Database statement_root is required for statement_file",
                operation,
            )
        root = self.statement_root
        try:
            path = (root / relative_path).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise self._statement_error(
                "Database statement_file cannot be resolved",
                operation,
                statement_file=raw_path,
            ) from exc
        if not path.is_relative_to(root):
            raise self._statement_error(
                "Database statement_file must remain within statement_root",
                operation,
                statement_file=raw_path,
            )
        if not path.is_file():
            raise self._statement_error(
                "Database statement_file must be a regular file",
                operation,
                statement_file=raw_path,
            )
        return path

    def _load_statement_file(self, path: Path, operation: ResourceOperation) -> _StatementFileValue:
        signature = self._stat_signature(path, operation)
        cached = self._statement_cache.get(path)
        if cached is not None and cached.signature == signature:
            return cached.value

        with self._statement_cache_lock:
            signature = self._stat_signature(path, operation)
            cached = self._statement_cache.get(path)
            if cached is not None and cached.signature == signature:
                return cached.value
            stable_signature, raw = self._stable_read(path, operation)
            value = self._parse_statement_file(path, raw, operation)
            self._statement_cache[path] = _StatementCacheEntry(stable_signature, value)
            return value

    def _stable_read(
        self, path: Path, operation: ResourceOperation
    ) -> tuple[_FileSignature, bytes]:
        for _ in range(_STABLE_READ_ATTEMPTS):
            try:
                with path.open("rb") as handle:
                    before = self._file_signature(os.fstat(handle.fileno()))
                    raw = handle.read()
                    after = self._file_signature(os.fstat(handle.fileno()))
            except OSError as exc:
                raise self._statement_error(
                    "Database statement_file cannot be read",
                    operation,
                    path=path,
                ) from exc
            current = self._stat_signature(path, operation)
            if before == after and self._same_file(before, current):
                return current, raw
        raise self._statement_error(
            "Database statement_file changed while being read",
            operation,
            path=path,
        )

    def _parse_statement_file(
        self, path: Path, raw: bytes, operation: ResourceOperation
    ) -> _StatementFileValue:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise self._statement_error(
                "Database statement_file must be valid UTF-8",
                operation,
                path=path,
            ) from exc
        if path.suffix.lower() == ".sql":
            return self._validated_statement(text, operation, source=str(path))
        try:
            parsed = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise self._statement_error(
                "Database statement catalog must be valid TOML",
                operation,
                path=path,
            ) from exc
        statements = parsed.get("statements")
        if not isinstance(statements, dict) or not statements:
            raise self._statement_error(
                "Database statement catalog requires a non-empty [statements] table",
                operation,
                path=path,
            )
        catalog: dict[str, str] = {}
        for raw_name, raw_statement in statements.items():
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise self._statement_error(
                    "Database statement catalog names must be non-empty strings",
                    operation,
                    path=path,
                )
            if not isinstance(raw_statement, str):
                raise self._statement_error(
                    "Database statement catalog values must be strings",
                    operation,
                    path=path,
                    statement_name=str(raw_name),
                )
            catalog[raw_name] = self._validated_statement(
                raw_statement,
                operation,
                source=str(path),
                statement_name=raw_name,
            )
        return catalog

    def _stat_signature(self, path: Path, operation: ResourceOperation) -> _FileSignature:
        try:
            stat = path.stat()
        except OSError as exc:
            raise self._statement_error(
                "Database statement_file cannot be inspected",
                operation,
                path=path,
            ) from exc
        return self._file_signature(stat)

    @staticmethod
    def _file_signature(stat: os.stat_result) -> _FileSignature:
        return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)

    @staticmethod
    def _same_file(opened: _FileSignature, current: _FileSignature) -> bool:
        opened_dev, opened_ino, opened_size, _ = opened
        current_dev, current_ino, current_size, _ = current
        if opened_size != current_size:
            return False
        if opened_ino and current_ino:
            return opened_dev == current_dev and opened_ino == current_ino
        return True

    def invalidate_statement_cache(self, statement_file: str | Path | None = None) -> None:
        """Invalidate all cached statements or one path relative to the configured root."""
        with self._statement_cache_lock:
            if statement_file is None:
                self._statement_cache.clear()
                return
            if self.statement_root is None:
                raise ResourceConfigurationError(
                    "Database statement_root is required to invalidate a statement file",
                    details={"resource": self.name},
                )
            relative_path = Path(statement_file)
            if relative_path.is_absolute():
                raise ResourceConfigurationError(
                    "Database statement cache path must be relative to statement_root",
                    details={"resource": self.name, "statement_file": str(statement_file)},
                )
            try:
                path = (self.statement_root / relative_path).resolve(strict=False)
            except (OSError, RuntimeError) as exc:
                raise ResourceConfigurationError(
                    "Database statement cache path cannot be resolved",
                    details={"resource": self.name, "statement_file": str(statement_file)},
                ) from exc
            if not path.is_relative_to(self.statement_root):
                raise ResourceConfigurationError(
                    "Database statement cache path must remain within statement_root",
                    details={"resource": self.name, "statement_file": str(statement_file)},
                )
            self._statement_cache.pop(path, None)

    def _validated_statement(
        self,
        value: Any,
        operation: ResourceOperation,
        *,
        source: str,
        statement_name: str | None = None,
    ) -> str:
        statement = self._validated_text(value, "statement", operation)
        if not statement.strip():
            raise self._statement_error(
                "Database statement cannot be empty",
                operation,
                source=source,
                statement_name=statement_name,
            )
        return statement

    def _validated_name(self, value: Any, operation: ResourceOperation, path: Path) -> str:
        name = self._validated_text(value, "statement_name", operation)
        if not name.strip():
            raise self._statement_error(
                "Database statement_name cannot be empty",
                operation,
                path=path,
            )
        return name

    def _validated_text(self, value: Any, field_name: str, operation: ResourceOperation) -> str:
        if not isinstance(value, str):
            raise self._statement_error(
                f"Database operation {field_name} must be a string",
                operation,
            )
        return value

    def _statement_error(
        self,
        message: str,
        operation: ResourceOperation,
        **details: object,
    ) -> ResourceConfigurationError:
        normalized_details: dict[str, Any] = {
            "resource": self.name,
            "action": operation.action,
        }
        normalized_details.update(
            {
                key: str(value) if isinstance(value, Path) else value
                for key, value in details.items()
            }
        )
        return ResourceConfigurationError(message, details=normalized_details)

    def fetch_mode(self, operation: ResourceOperation) -> FetchMode:
        value = str(operation.params.get("fetch", self.default_fetch(operation.action))).lower()
        if value not in {"none", "one", "many", "value"}:
            raise ResourceConfigurationError(
                "Unsupported database fetch mode",
                details={"resource": self.name, "fetch": value},
            )
        return cast(FetchMode, value)

    def default_fetch(self, action: str) -> FetchMode:
        if action == "select":
            return "many"
        if action in {"insert", "update", "delete"}:
            return "none"
        return "one"

    def timeout_for(self, operation: ResourceOperation) -> float:
        return operation.timeout_seconds or self.timeout_seconds

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        raise ResourceConfigurationError(
            "Database driver plugin is not installed for this provider",
            details={"resource": self.name, "database_type": self.database_type},
        )
