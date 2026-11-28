"""Read the tables, columns and rows of a Spider SQLite database."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SqliteTable:
    """A table read from SQLite: lowercased name, (column, declared type), rows."""

    name: str
    columns: tuple[tuple[str, str], ...]
    rows: tuple[tuple[Any, ...], ...]

    def column_values(self, column: str) -> list[Any]:
        """Return every value of one column; an unknown column raises KeyError."""
        names = [name for name, _ in self.columns]
        if column not in names:
            raise KeyError(f"{self.name} has no column {column!r}")
        index = names.index(column)
        return [row[index] for row in self.rows]


def decode_text(raw: bytes) -> str:
    """Decode SQLite text; Spider has a few non-UTF-8 bytes, kept as U+FFFD."""
    return raw.decode("utf-8", errors="replace")


def _read_table(connection: sqlite3.Connection, name: str) -> SqliteTable:
    """Read one table's columns and rows."""
    quoted = '"' + name.replace('"', '""') + '"'
    columns = tuple(
        (column_name.lower(), declared_type or "")
        for _, column_name, declared_type, *_ in connection.execute(
            f"PRAGMA table_info({quoted})"
        )
    )
    rows = tuple(connection.execute(f"SELECT * FROM {quoted}").fetchall())
    return SqliteTable(name.lower(), columns, rows)


def read_sqlite_tables(path: Path) -> list[SqliteTable]:
    """Return every user table of a SQLite file, read-only, sorted by name."""
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database {path} not found")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.text_factory = decode_text
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return [_read_table(connection, name) for name in names]
    finally:
        connection.close()
