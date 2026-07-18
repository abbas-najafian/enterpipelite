from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.database import DatabaseOperation, DatabaseProvider


def provider(root: Path | None) -> DatabaseProvider:
    return DatabaseProvider(
        "main",
        database_type="test",
        dsn_env="TEST_DSN",
        statement_root=root,
    )


def test_inline_and_public_database_operation_statement_are_supported() -> None:
    database = provider(None)

    assert (
        database.operation_statement(
            ResourceOperation(action="select", params={"statement": "SELECT 1"})
        )
        == "SELECT 1"
    )
    operation = DatabaseOperation(action="select", statement="SELECT 2")
    assert operation.statement == "SELECT 2"
    assert operation.params == {}
    assert database.operation_statement(operation) == "SELECT 2"


def test_database_operation_field_and_params_compatibility() -> None:
    database = provider(None)
    assert (
        database.operation_statement(
            DatabaseOperation(
                action="select",
                statement="SELECT 1",
                params={"statement": "SELECT 1"},
            )
        )
        == "SELECT 1"
    )

    with pytest.raises(ResourceConfigurationError, match="conflicting statement values"):
        database.operation_statement(
            DatabaseOperation(
                action="select",
                statement="SELECT 1",
                params={"statement": "SELECT 2"},
            )
        )


def test_loads_sql_and_toml_statement_files(tmp_path: Path) -> None:
    sql_path = tmp_path / "one.sql"
    sql_path.write_text("SELECT :id", encoding="utf-8")
    catalog_path = tmp_path / "catalog.toml"
    catalog_path.write_text(
        '[statements]\nby_id = "SELECT * FROM items WHERE id = :id"\nall = "SELECT * FROM items"\n',
        encoding="utf-8",
    )
    database = provider(tmp_path)

    assert (
        database.operation_statement(
            ResourceOperation(action="select", params={"statement_file": "one.sql"})
        )
        == "SELECT :id"
    )
    assert (
        database.operation_statement(
            DatabaseOperation(
                action="select",
                statement_file="catalog.toml",
                statement_name="by_id",
            )
        )
        == "SELECT * FROM items WHERE id = :id"
    )


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"statement_file": "query.txt"}, ".sql or .toml"),
        ({"statement_file": "catalog.toml"}, "require statement_name"),
        (
            {"statement_file": "query.sql", "statement_name": "unused"},
            "do not accept statement_name",
        ),
        (
            {"statement": "SELECT 1", "statement_file": "query.sql"},
            "both statement and statement_file",
        ),
    ],
)
def test_rejects_invalid_statement_source_combinations(
    tmp_path: Path, params: dict[str, str], message: str
) -> None:
    (tmp_path / "query.txt").write_text("SELECT 1", encoding="utf-8")
    (tmp_path / "query.sql").write_text("SELECT 1", encoding="utf-8")
    (tmp_path / "catalog.toml").write_text('[statements]\none = "SELECT 1"\n', encoding="utf-8")

    with pytest.raises(ResourceConfigurationError, match=message):
        provider(tmp_path).operation_statement(ResourceOperation(action="select", params=params))


def test_requires_statement_root_for_file_source() -> None:
    with pytest.raises(ResourceConfigurationError, match="statement_root"):
        provider(None).operation_statement(
            ResourceOperation(action="select", params={"statement_file": "query.sql"})
        )


def test_statement_root_is_canonicalized_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "query.sql").write_text("SELECT 1", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    database = provider(Path("root"))

    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)

    assert database.statement_root == root.resolve()
    assert (
        database.operation_statement(
            ResourceOperation(action="select", params={"statement_file": "query.sql"})
        )
        == "SELECT 1"
    )


def test_rejects_parent_escape_and_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.sql"
    outside.write_text("SELECT 1", encoding="utf-8")
    database = provider(root)

    with pytest.raises(ResourceConfigurationError, match="within statement_root"):
        database.operation_statement(
            ResourceOperation(action="select", params={"statement_file": "../outside.sql"})
        )

    link = root / "link.sql"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(ResourceConfigurationError, match="within statement_root"):
        database.operation_statement(
            ResourceOperation(action="select", params={"statement_file": "link.sql"})
        )


def test_validates_utf8_toml_schema_and_empty_statements(tmp_path: Path) -> None:
    database = provider(tmp_path)
    invalid_utf8 = tmp_path / "invalid.sql"
    invalid_utf8.write_bytes(b"\xff")
    empty_sql = tmp_path / "empty.sql"
    empty_sql.write_text(" \n", encoding="utf-8")
    bad_schema = tmp_path / "bad.toml"
    bad_schema.write_text('[other]\none = "SELECT 1"\n', encoding="utf-8")
    bad_value = tmp_path / "bad-value.toml"
    bad_value.write_text("[statements]\none = 1\n", encoding="utf-8")

    cases = [
        ({"statement_file": "invalid.sql"}, "valid UTF-8"),
        ({"statement_file": "empty.sql"}, "cannot be empty"),
        (
            {"statement_file": "bad.toml", "statement_name": "one"},
            r"non-empty \[statements\]",
        ),
        (
            {"statement_file": "bad-value.toml", "statement_name": "one"},
            "values must be strings",
        ),
    ]
    for params, message in cases:
        with pytest.raises(ResourceConfigurationError, match=message):
            database.operation_statement(ResourceOperation(action="select", params=params))


def test_cache_stats_each_call_and_reloads_only_after_signature_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "query.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    database = provider(tmp_path)
    operation = ResourceOperation(action="select", params={"statement_file": "query.sql"})
    read_calls = 0
    original_open = Path.open

    def counting_open(self: Path, *args, **kwargs):
        nonlocal read_calls
        read_calls += 1
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counting_open)

    assert database.operation_statement(operation) == "SELECT 1"
    assert database.operation_statement(operation) == "SELECT 1"
    assert read_calls == 1

    path.write_text("SELECT 2", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    assert database.operation_statement(operation) == "SELECT 2"
    assert read_calls == 3


def test_invalid_changed_file_fails_closed_without_serving_cached_statement(tmp_path: Path) -> None:
    path = tmp_path / "query.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    database = provider(tmp_path)
    operation = ResourceOperation(action="select", params={"statement_file": "query.sql"})
    assert database.operation_statement(operation) == "SELECT 1"

    path.write_text("", encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    with pytest.raises(ResourceConfigurationError, match="cannot be empty"):
        database.operation_statement(operation)


def test_concurrent_cache_miss_reads_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "query.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    database = provider(tmp_path)
    operation = ResourceOperation(action="select", params={"statement_file": "query.sql"})
    read_calls = 0
    calls_lock = threading.Lock()
    original_open = Path.open

    def counting_open(self: Path, *args, **kwargs):
        nonlocal read_calls
        with calls_lock:
            read_calls += 1
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counting_open)
    barrier = threading.Barrier(8)
    results: list[str] = []

    def load() -> None:
        barrier.wait()
        results.append(database.operation_statement(operation))

    threads = [threading.Thread(target=load) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == ["SELECT 1"] * 8
    assert read_calls == 1


def test_stable_read_uses_one_open_handle_and_rejects_path_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "query.sql"
    replacement = tmp_path / "replacement.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    replacement.write_text("SELECT 2", encoding="utf-8")
    database = provider(tmp_path)
    operation = ResourceOperation(action="select", params={"statement_file": "query.sql"})
    real_open = Path.open
    replaced = False

    class ReplacingHandle:
        def __init__(self, handle):
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._handle.close()
            return False

        def fileno(self):
            return self._handle.fileno()

        def read(self):
            nonlocal replaced
            raw = self._handle.read()
            if not replaced:
                replaced = True
                try:
                    os.replace(replacement, path)
                except PermissionError:
                    pytest.skip("open-file replacement is unavailable on this platform")
            return raw

    def replacing_open(self: Path, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        if self == path and "b" in str(args[0] if args else kwargs.get("mode", "r")):
            return ReplacingHandle(handle)
        return handle

    monkeypatch.setattr(Path, "open", replacing_open)

    assert database.operation_statement(operation) == "SELECT 2"
    assert database.operation_statement(operation) == "SELECT 2"


def test_invalidate_statement_cache_forces_reload_after_metadata_collision(tmp_path: Path) -> None:
    path = tmp_path / "query.sql"
    path.write_text("SELECT 1", encoding="utf-8")
    database = provider(tmp_path)
    operation = ResourceOperation(action="select", params={"statement_file": "query.sql"})
    assert database.operation_statement(operation) == "SELECT 1"
    path.write_text("SELECT 2", encoding="utf-8")
    cached = database._statement_cache[path.resolve()]
    current_signature = database._stat_signature(path.resolve(), operation)
    object.__setattr__(cached, "signature", current_signature)

    assert database.operation_statement(operation) == "SELECT 1"
    database.invalidate_statement_cache("query.sql")
    assert database.operation_statement(operation) == "SELECT 2"


def test_invalidate_statement_cache_rejects_escape(tmp_path: Path) -> None:
    database = provider(tmp_path)

    with pytest.raises(ResourceConfigurationError, match="within statement_root"):
        database.invalidate_statement_cache("../outside.sql")
