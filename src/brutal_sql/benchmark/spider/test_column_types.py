"""Unit tests for choosing Postgres column types and converting values."""

import pytest

from brutal_sql.benchmark.spider.column_types import (
    choose_table_types,
    convert_value,
    declared_postgres_type,
    fits_type,
    postgres_type_for,
)
from brutal_sql.benchmark.spider.spider_catalog import (
    SpiderDatabase,
    SpiderForeignKey,
)
from brutal_sql.benchmark.spider.sqlite_reader import SqliteTable


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("INTEGER", "bigint"),
        ("int", "bigint"),
        ("bool", "bigint"),
        ("REAL", "double precision"),
        ("decimal(10,2)", "double precision"),
        ("FLOAT", "double precision"),
        ("DATETIME", "timestamp"),
        ("TIMESTAMP", "timestamp"),
        ("DATE", "date"),
        ("VARCHAR(20)", "text"),
        ("", "text"),
    ],
)
def test_declared_postgres_type(declared: str, expected: str) -> None:
    assert declared_postgres_type(declared) == expected


@pytest.mark.parametrize(
    ("value", "postgres_type", "expected"),
    [
        (5, "bigint", 5),
        (" 42 ", "bigint", 42),
        ("-3", "bigint", -3),
        (2, "double precision", 2.0),
        ("2.5", "double precision", 2.5),
        ("2026-03-01", "date", "2026-03-01"),
        ("2026-03-01 09:30:00", "timestamp", "2026-03-01 09:30:00"),
        (7, "text", "7"),
        (b"caf\xc3\xa9", "text", "café"),
        (None, "bigint", None),
    ],
)
def test_convert_value_converts_fitting_values(
    value: object, postgres_type: str, expected: object
) -> None:
    assert convert_value(value, postgres_type) == expected


@pytest.mark.parametrize(
    ("value", "postgres_type"),
    [
        ("", "bigint"),
        ("1.5", "bigint"),
        (2.0, "bigint"),
        (True, "bigint"),
        (2**63, "bigint"),
        ("abc", "double precision"),
        ("nan", "double precision"),
        (b"\x00", "double precision"),
        ("20000103", "date"),
        ("2026-02-30", "date"),
        ("yesterday", "timestamp"),
        (5, "timestamp"),
    ],
)
def test_convert_value_rejects_values_that_do_not_fit(
    value: object, postgres_type: str
) -> None:
    with pytest.raises(ValueError):
        convert_value(value, postgres_type)


def test_convert_value_rejects_unknown_type() -> None:
    with pytest.raises(KeyError):
        convert_value(1, "money")


def test_fits_type() -> None:
    assert fits_type([1, None, "2"], "bigint")
    assert not fits_type([1, "T"], "bigint")


def test_postgres_type_for_keeps_declared_type_when_values_fit() -> None:
    assert postgres_type_for("INT", [1, 2, None]) == ("bigint", False)
    assert postgres_type_for("text", [1, "a"]) == ("text", False)


def test_postgres_type_for_falls_back_to_text_when_a_value_does_not_fit() -> None:
    assert postgres_type_for("bool", ["T", "F"]) == ("text", True)
    assert postgres_type_for("DATE", ["20000103"]) == ("text", True)


def make_tables() -> list[SqliteTable]:
    """A parent with an int id and a child whose parent column is declared text."""
    parent = SqliteTable("parent", (("id", "int"),), ((1,), (2,)))
    child = SqliteTable(
        "child",
        (("id", "int"), ("parent_id", "text"), ("note", "text")),
        ((10, "1", "x"), (11, "2", "y")),
    )
    return [parent, child]


def database_with(*keys: SpiderForeignKey) -> SpiderDatabase:
    """A database with parent and child primary keys and the given foreign keys."""
    return SpiderDatabase("test", {"parent": ("id",), "child": ("id",)}, keys)


def test_choose_table_types_aligns_foreign_key_column_with_its_target() -> None:
    key = SpiderForeignKey("child", ("parent_id",), "parent", ("id",))
    types, notes = choose_table_types(make_tables(), database_with(key))
    assert types == {"parent": ["bigint"], "child": ["bigint", "bigint", "text"]}
    assert notes == ["child.parent_id: text -> bigint (foreign key)"]


def test_choose_table_types_keeps_text_when_values_do_not_fit_target() -> None:
    key = SpiderForeignKey("child", ("note",), "parent", ("id",))
    types, notes = choose_table_types(make_tables(), database_with(key))
    assert types["child"] == ["bigint", "text", "text"]
    assert notes == []


def test_choose_table_types_ignores_keys_on_unknown_columns() -> None:
    key = SpiderForeignKey("child", ("missing",), "parent", ("id",))
    types, notes = choose_table_types(make_tables(), database_with(key))
    assert types["child"] == ["bigint", "text", "text"]
    assert notes == []


def test_choose_table_types_notes_text_fallbacks() -> None:
    flags = SqliteTable("flags", (("is_on", "bool"),), (("T",),))
    types, notes = choose_table_types([flags], SpiderDatabase("t", {}, ()))
    assert types == {"flags": ["text"]}
    assert notes == ["flags.is_on: bool -> text (values)"]


def test_postgres_type_for_falls_back_to_a_number_for_native_numbers() -> None:
    assert postgres_type_for("DATE", [19680831, None]) == ("bigint", True)
    assert postgres_type_for("DATE", [19680831, 1.5]) == ("double precision", True)


def test_postgres_type_for_mixed_values_fall_back_to_text() -> None:
    assert postgres_type_for("DATE", [19680831, "unknown"]) == ("text", True)
    assert postgres_type_for("INT", [None, None, "x"]) == ("text", True)
