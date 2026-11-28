"""Unit tests for reading SQLite files."""

import sqlite3
from pathlib import Path

import pytest

from brutal_sql.benchmark.spider.sqlite_reader import read_sqlite_tables


def make_sqlite(path: Path) -> Path:
    """Create a SQLite file with two tables, one mixed-case and one empty."""
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE "Singer" ("Singer_ID" int, "Name" text, odd);
        INSERT INTO "Singer" VALUES (1, 'Ana', NULL), (2, 'Bo', 3.5);
        CREATE TABLE empty_one (id INTEGER PRIMARY KEY);
        """)
    connection.execute(
        'INSERT INTO "Singer" VALUES (3, CAST(? AS TEXT), 1)', (b"caf\xe9",)
    )
    connection.commit()
    connection.close()
    return path


def test_read_sqlite_tables_reads_names_columns_and_rows(tmp_path: Path) -> None:
    tables = read_sqlite_tables(make_sqlite(tmp_path / "db.sqlite"))
    assert sorted(table.name for table in tables) == ["empty_one", "singer"]
    singer = next(table for table in tables if table.name == "singer")
    assert singer.columns == (("singer_id", "INT"), ("name", "TEXT"), ("odd", ""))
    assert singer.rows[:2] == ((1, "Ana", None), (2, "Bo", 3.5))


def test_invalid_utf8_text_is_kept_with_replacement_character(tmp_path: Path) -> None:
    tables = read_sqlite_tables(make_sqlite(tmp_path / "db.sqlite"))
    singer = next(table for table in tables if table.name == "singer")
    assert singer.rows[2][1] == "caf�"


def test_column_values(tmp_path: Path) -> None:
    tables = read_sqlite_tables(make_sqlite(tmp_path / "db.sqlite"))
    singer = next(table for table in tables if table.name == "singer")
    assert singer.column_values("singer_id") == [1, 2, 3]
    with pytest.raises(KeyError, match="no column 'age'"):
        singer.column_values("age")


def test_empty_table_has_no_rows(tmp_path: Path) -> None:
    tables = read_sqlite_tables(make_sqlite(tmp_path / "db.sqlite"))
    empty = next(table for table in tables if table.name == "empty_one")
    assert empty.rows == ()


def test_missing_sqlite_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="absent.sqlite"):
        read_sqlite_tables(tmp_path / "absent.sqlite")
