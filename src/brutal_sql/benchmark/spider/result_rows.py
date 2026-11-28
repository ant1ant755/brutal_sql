"""Make query results storable as JSON and compare SQLite with Postgres results."""

import datetime
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from brutal_sql.benchmark.spider.sqlite_reader import decode_text

FLOAT_DIGITS = 6
NUMBER_PATTERN = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
SHOWN_DIFFERENCES = 3
Rows = tuple[tuple[Any, ...], ...]


def json_ready_value(value: object) -> Any:
    """Turn one result value into a JSON value.

    Decimal becomes float, dates and times ISO strings (space between date
    and time, as SQLite stores them), bytes text. Other types raise TypeError.
    """
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return decode_text(value)
    raise TypeError(f"cannot store a {type(value).__name__} result value")


def json_ready_rows(rows: Iterable[Sequence[Any]]) -> Rows:
    """Turn every value of every row into a JSON value."""
    return tuple(tuple(json_ready_value(value) for value in row) for row in rows)


def comparable_value(value: object) -> Any:
    """Return a value to compare: numbers as floats rounded to 6 places.

    A string that spells a number counts as that number: B.03 stores a column
    as text when SQLite mixes numbers with words, so Postgres returns '1987'
    where SQLite returns 1987.
    """
    value = json_ready_value(value)
    if isinstance(value, str) and NUMBER_PATTERN.fullmatch(value.strip()):
        value = float(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), FLOAT_DIGITS)
    return value


def _comparable_rows(rows: Iterable[Sequence[Any]]) -> list[tuple[Any, ...]]:
    """Return rows of comparable values."""
    return [tuple(comparable_value(value) for value in row) for row in rows]


def compare_results(
    sqlite_rows: Iterable[Sequence[Any]],
    postgres_rows: Iterable[Sequence[Any]],
    ordered: bool,
) -> str | None:
    """Return None when the results match, else a short description of how not.

    Row order only counts when ordered is True; duplicates always count.
    """
    sqlite, postgres = _comparable_rows(sqlite_rows), _comparable_rows(postgres_rows)
    if (sqlite == postgres) if ordered else Counter(sqlite) == Counter(postgres):
        return None
    if Counter(sqlite) == Counter(postgres):
        return "same rows, different order"
    only_sqlite = list((Counter(sqlite) - Counter(postgres)).elements())
    only_postgres = list((Counter(postgres) - Counter(sqlite)).elements())
    return (
        f"sqlite has {len(sqlite)} rows, postgres {len(postgres)}; "
        f"only in sqlite: {only_sqlite[:SHOWN_DIFFERENCES]}; "
        f"only in postgres: {only_postgres[:SHOWN_DIFFERENCES]}"
    )
