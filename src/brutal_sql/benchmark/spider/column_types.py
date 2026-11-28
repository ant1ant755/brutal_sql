"""Choose a Postgres type for each Spider column and convert values to it.

SQLite lets any column hold any value, so Spider's declared types are a hint:
a column only gets a non-text type when every value converts to it.
"""

import datetime
import math
import re
from collections.abc import Callable, Iterable
from typing import Any

from brutal_sql.benchmark.spider.spider_catalog import SpiderDatabase
from brutal_sql.benchmark.spider.sqlite_reader import SqliteTable, decode_text

TEXT = "text"
INTEGER_PATTERN = re.compile(r"[+-]?\d+")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
INTEGER_LIMIT = 2**63
NUMBER_FALLBACKS = ("bigint", "double precision")
DECLARED_TYPE_WORDS = (
    (("INT", "BOOL"), "bigint"),
    (("REAL", "FLOAT", "DOUBLE", "DECIMAL", "NUMERIC", "NUMBER"), "double precision"),
    (("DATETIME", "TIMESTAMP"), "timestamp"),
    (("DATE",), "date"),
)


def _to_integer(value: object) -> int:
    """Return value as a bigint-sized int; raise ValueError if it isn't one."""
    if isinstance(value, str) and INTEGER_PATTERN.fullmatch(value.strip()):
        value = int(value)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"not an integer: {value!r}")
    if not -INTEGER_LIMIT <= value < INTEGER_LIMIT:
        raise ValueError(f"integer out of bigint range: {value!r}")
    return value


def _to_number(value: object) -> float:
    """Return value as a finite float; raise ValueError if it isn't a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"not a number: {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"not a finite number: {value!r}")
    return number


def _to_date(value: object) -> str:
    """Return a 'YYYY-MM-DD' string unchanged; raise ValueError otherwise."""
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
        raise ValueError(f"not a date: {value!r}")
    datetime.date.fromisoformat(value)
    return value


def _to_timestamp(value: object) -> str:
    """Return an ISO date-time string unchanged; raise ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError(f"not a timestamp: {value!r}")
    datetime.datetime.fromisoformat(value)
    return value


def _to_text(value: object) -> str:
    """Return value as text; bytes are decoded as UTF-8."""
    if isinstance(value, bytes):
        return decode_text(value)
    return value if isinstance(value, str) else str(value)


CONVERTERS: dict[str, Callable[[object], Any]] = {
    "bigint": _to_integer,
    "double precision": _to_number,
    "date": _to_date,
    "timestamp": _to_timestamp,
    TEXT: _to_text,
}


def convert_value(value: object, postgres_type: str) -> Any:
    """Convert one value for a column of postgres_type; None stays None.

    Raises ValueError if the value does not fit and KeyError for an unknown type.
    """
    return None if value is None else CONVERTERS[postgres_type](value)


def fits_type(values: Iterable[object], postgres_type: str) -> bool:
    """True when every value converts to postgres_type."""
    try:
        for value in values:
            convert_value(value, postgres_type)
    except ValueError:
        return False
    return True


def declared_postgres_type(declared_type: str) -> str:
    """Return the Postgres type a declared SQLite type asks for."""
    declared = declared_type.upper()
    for words, postgres_type in DECLARED_TYPE_WORDS:
        if any(word in declared for word in words):
            return postgres_type
    return TEXT


def _native_number_type(values: list[Any]) -> str | None:
    """Return bigint or double precision when every value is a SQLite number."""
    present = [value for value in values if value is not None]
    if not present or not all(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        for value in present
    ):
        return None
    return next((t for t in NUMBER_FALLBACKS if fits_type(present, t)), None)


def postgres_type_for(declared_type: str, values: Iterable[Any]) -> tuple[str, bool]:
    """Return (Postgres type, fell back from the declared type) for a column.

    The declared type picks a candidate. If any value does not convert to it,
    the column becomes bigint or double precision when every value is stored
    as a number in SQLite (e.g. dates kept as 19680831), else text; the second
    item is then True.
    """
    values = list(values)
    candidate = declared_postgres_type(declared_type)
    if candidate == TEXT or fits_type(values, candidate):
        return candidate, False
    return _native_number_type(values) or TEXT, True


def _table_column_types(table: SqliteTable) -> tuple[list[str], list[str]]:
    """Return the Postgres type of each column and a note for each fallback."""
    types, notes = [], []
    for column, declared in table.columns:
        postgres_type, fell_back = postgres_type_for(
            declared, table.column_values(column)
        )
        types.append(postgres_type)
        if fell_back:
            notes.append(
                f"{table.name}.{column}: {declared} -> {postgres_type} (values)"
            )
    return types, notes


def _align_pair(
    tables: dict[str, SqliteTable],
    types: dict[str, list[str]],
    source: tuple[str, str],
    target: tuple[str, str],
) -> str | None:
    """Give source column target's type if all its values fit; return a note."""
    columns = {name: [c for c, _ in table.columns] for name, table in tables.items()}
    if source[1] not in columns.get(source[0], []):
        return None
    if target[1] not in columns.get(target[0], []):
        return None
    source_index = columns[source[0]].index(source[1])
    source_type = types[source[0]][source_index]
    target_type = types[target[0]][columns[target[0]].index(target[1])]
    values = tables[source[0]].column_values(source[1])
    if source_type == target_type or not fits_type(values, target_type):
        return None
    types[source[0]][source_index] = target_type
    return f"{source[0]}.{source[1]}: {source_type} -> {target_type} (foreign key)"


def choose_table_types(
    tables: list[SqliteTable], database: SpiderDatabase
) -> tuple[dict[str, list[str]], list[str]]:
    """Return table -> column types, and a note for every type change made.

    Each column's type comes from its declared type and values. Then each
    foreign key column takes the type of the column it refers to, when all of
    its values fit, so that Postgres can add the key.
    """
    by_name = {table.name: table for table in tables}
    types, notes = {}, []
    for table in tables:
        types[table.name], fallbacks = _table_column_types(table)
        notes.extend(fallbacks)
    for key in database.foreign_keys:
        for column, referred in zip(key.columns, key.referred_columns):
            source, target = (key.table, column), (key.referred_table, referred)
            note = _align_pair(by_name, types, source, target)
            if note:
                notes.append(note)
    return types, notes
