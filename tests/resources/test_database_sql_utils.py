from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError
from enterpipelite.resources.sql_utils import (
    PlaceholderStyle,
    compile_named_parameters,
    cursor_columns,
    jsonable,
    rows_to_dicts,
)


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("postgres", "WHERE id = $1 OR parent_id = $2 AND name = $3"),
        ("format", "WHERE id = %s OR parent_id = %s AND name = %s"),
        ("qmark", "WHERE id = ? OR parent_id = ? AND name = ?"),
    ],
)
def test_compile_named_parameters_preserves_styles_order_and_values(
    style: PlaceholderStyle,
    expected: str,
) -> None:
    dangerous_value = "1; DROP TABLE items"
    compiled = compile_named_parameters(
        "WHERE id = :id OR parent_id = :id AND name = :name",
        {"id": dangerous_value, "name": "Book"},
        style=style,
    )

    assert compiled.statement == expected
    assert dangerous_value not in compiled.statement
    assert compiled.values == (dangerous_value, dangerous_value, "Book")
    assert compiled.names == ("id", "id", "name")


def test_compile_named_parameters_only_replaces_placeholders_in_sql_code() -> None:
    statement = (
        "SELECT ':single'' :still_single', :first, "
        '"double"":still_double", :second, '
        "`back``:still_backtick`, :third, "
        "[bracket]]:still_bracket], :fourth\n"
        "-- :dash_comment\r\n"
        ":fifth # :hash_comment\n"
        ":sixth /* :block_comment /* :nested_comment */ :still_block */ :seventh, "
        "$$ :untagged_dollar $$, :eighth, "
        "$tag_1$ :tagged_dollar $tag_1$, :ninth, "
        ":cast::int"
    )
    names = (
        "first",
        "second",
        "third",
        "fourth",
        "fifth",
        "sixth",
        "seventh",
        "eighth",
        "ninth",
        "cast",
    )
    params = {name: position for position, name in enumerate(names, start=1)}

    compiled = compile_named_parameters(statement, params, style="qmark")

    assert compiled.statement == (
        "SELECT ':single'' :still_single', ?, "
        '"double"":still_double", ?, '
        "`back``:still_backtick`, ?, "
        "[bracket]]:still_bracket], ?\n"
        "-- :dash_comment\r\n"
        "? # :hash_comment\n"
        "? /* :block_comment /* :nested_comment */ :still_block */ ?, "
        "$$ :untagged_dollar $$, ?, "
        "$tag_1$ :tagged_dollar $tag_1$, ?, "
        "?::int"
    )
    assert compiled.names == names
    assert compiled.values == tuple(range(1, 11))


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT ':ignored",
        'SELECT ":ignored',
        "SELECT `:ignored",
        "SELECT [:ignored",
        "SELECT -- :ignored",
        "SELECT # :ignored",
        "SELECT /* :ignored",
        "SELECT $$ :ignored",
        "SELECT $tag$ :ignored",
    ],
)
def test_compile_named_parameters_skips_unterminated_non_code_regions(statement: str) -> None:
    compiled = compile_named_parameters(statement, {}, style="postgres")

    assert compiled.statement == statement
    assert compiled.values == ()
    assert compiled.names == ()


def test_compile_named_parameters_requires_a_valid_parameter_name() -> None:
    compiled = compile_named_parameters(
        "SELECT :_valid, :valid2, :2invalid, :, value:other",
        {"_valid": 1, "valid2": 2, "other": 3},
        style="postgres",
    )

    assert compiled.statement == "SELECT $1, $2, :2invalid, :, value$3"
    assert compiled.values == (1, 2, 3)
    assert compiled.names == ("_valid", "valid2", "other")


def test_compile_named_parameters_does_not_treat_positional_dollars_as_quotes() -> None:
    compiled = compile_named_parameters(
        "SELECT $1, identifier$tag$ + :actual",
        {"actual": 1},
        style="postgres",
    )

    assert compiled.statement == "SELECT $1, identifier$tag$ + $1"
    assert compiled.values == (1,)
    assert compiled.names == ("actual",)


def test_compile_named_parameters_rejects_missing_actual_param() -> None:
    with pytest.raises(ResourceConfigurationError) as exc_info:
        compile_named_parameters(
            "SELECT ':ignored', :missing, :later",
            {"later": 2},
            style="postgres",
        )

    assert exc_info.value.details == {"parameter": "missing"}


def test_jsonable_normalizes_common_database_values() -> None:
    result = jsonable(
        {
            "price": Decimal("12.30"),
            "created": datetime(2026, 7, 11, 12, 0, 0),
            "day": date(2026, 7, 11),
            "blob": b"ok",
        }
    )

    assert result == {
        "price": "12.30",
        "created": "2026-07-11T12:00:00",
        "day": "2026-07-11",
        "blob": "b2s=",
    }


def test_rows_to_dicts_with_cursor_description() -> None:
    rows = [(1, "Book")]
    description = [("id",), ("name",)]

    assert cursor_columns(description) == ("id", "name")
    assert rows_to_dicts(rows, cursor_columns(description)) == [{"id": 1, "name": "Book"}]
