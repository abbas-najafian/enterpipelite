from __future__ import annotations

import base64
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal

from enterpipelite.core.exceptions import ResourceConfigurationError

PlaceholderStyle = Literal["postgres", "format", "qmark"]


@dataclass(frozen=True)
class CompiledSQL:
    statement: str
    values: tuple[Any, ...]
    names: tuple[str, ...]


def _is_parameter_start(character: str) -> bool:
    return character == "_" or "A" <= character <= "Z" or "a" <= character <= "z"


def _is_parameter_character(character: str) -> bool:
    return _is_parameter_start(character) or "0" <= character <= "9"


def _quoted_end(statement: str, start: int, closing: str) -> int:
    index = start + 1
    while index < len(statement):
        if statement[index] != closing:
            index += 1
            continue
        if index + 1 < len(statement) and statement[index + 1] == closing:
            index += 2
            continue
        return index + 1
    return len(statement)


def _line_comment_end(statement: str, start: int) -> int:
    index = start
    while index < len(statement) and statement[index] not in "\r\n":
        index += 1
    return index


def _block_comment_end(statement: str, start: int) -> int:
    depth = 1
    index = start + 2
    while index < len(statement):
        if statement.startswith("/*", index):
            depth += 1
            index += 2
            continue
        if statement.startswith("*/", index):
            depth -= 1
            index += 2
            if depth == 0:
                return index
            continue
        index += 1
    return len(statement)


def _dollar_quote_delimiter(statement: str, start: int) -> str | None:
    if start > 0 and (_is_parameter_character(statement[start - 1]) or statement[start - 1] == "$"):
        return None
    if start + 1 >= len(statement):
        return None
    if statement[start + 1] == "$":
        return "$$"
    if not _is_parameter_start(statement[start + 1]):
        return None

    index = start + 2
    while index < len(statement) and _is_parameter_character(statement[index]):
        index += 1
    if index < len(statement) and statement[index] == "$":
        return statement[start : index + 1]
    return None


def _parameter_marker(style: PlaceholderStyle, position: int) -> str:
    if style == "postgres":
        return f"${position}"
    if style == "format":
        return "%s"
    return "?"


def compile_named_parameters(
    statement: str,
    params: Mapping[str, Any],
    *,
    style: PlaceholderStyle,
) -> CompiledSQL:
    names: list[str] = []
    compiled: list[str] = []
    index = 0

    while index < len(statement):
        character = statement[index]

        if character in {"'", '"', "`"}:
            end = _quoted_end(statement, index, character)
            compiled.append(statement[index:end])
            index = end
            continue

        if character == "[":
            end = _quoted_end(statement, index, "]")
            compiled.append(statement[index:end])
            index = end
            continue

        if statement.startswith("--", index):
            end = _line_comment_end(statement, index + 2)
            compiled.append(statement[index:end])
            index = end
            continue

        if character == "#":
            end = _line_comment_end(statement, index + 1)
            compiled.append(statement[index:end])
            index = end
            continue

        if statement.startswith("/*", index):
            end = _block_comment_end(statement, index)
            compiled.append(statement[index:end])
            index = end
            continue

        if character == "$":
            delimiter = _dollar_quote_delimiter(statement, index)
            if delimiter is not None:
                closing = statement.find(delimiter, index + len(delimiter))
                end = len(statement) if closing == -1 else closing + len(delimiter)
                compiled.append(statement[index:end])
                index = end
                continue

        if character != ":":
            compiled.append(character)
            index += 1
            continue

        if statement.startswith("::", index):
            compiled.append("::")
            index += 2
            continue

        if index > 0 and statement[index - 1] == ":":
            compiled.append(character)
            index += 1
            continue

        name_start = index + 1
        if name_start >= len(statement) or not _is_parameter_start(statement[name_start]):
            compiled.append(character)
            index += 1
            continue

        name_end = name_start + 1
        while name_end < len(statement) and _is_parameter_character(statement[name_end]):
            name_end += 1
        name = statement[name_start:name_end]
        if name not in params:
            raise ResourceConfigurationError(
                "SQL parameter is missing",
                details={"parameter": name},
            )
        names.append(name)
        compiled.append(_parameter_marker(style, len(names)))
        index = name_end

    return CompiledSQL("".join(compiled), tuple(params[name] for name in names), tuple(names))


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [jsonable(item) for item in value]
    return value


def row_to_dict(row: Any, columns: Sequence[str] | None = None) -> dict[str, Any]:
    if isinstance(row, Mapping):
        return {str(key): jsonable(value) for key, value in row.items()}
    if columns is not None:
        return {column: jsonable(value) for column, value in zip(columns, row, strict=False)}
    if hasattr(row, "keys"):
        return {str(key): jsonable(row[key]) for key in row}
    raise TypeError(f"Cannot convert row of type {type(row).__name__} to dict")


def rows_to_dicts(
    rows: Sequence[Any], columns: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    return [row_to_dict(row, columns) for row in rows]


def cursor_columns(description: Sequence[Any] | None) -> tuple[str, ...]:
    if not description:
        return ()
    return tuple(str(column[0]) for column in description)
