"""Spider's tables.json as plain records: tables, primary keys and foreign keys.

Names are lowercased, so the Postgres schema built from them can be queried
with Spider's case-insensitive SQL.
"""

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brutal_sql.benchmark.spider.fetch import SpiderFetchError

TABLES_FILE = "tables.json"
DEV_FILE = "dev.json"
ColumnPair = tuple[str, str]


@dataclass(frozen=True)
class SpiderForeignKey:
    """A foreign key from columns of table to referred columns of referred_table."""

    table: str
    columns: tuple[str, ...]
    referred_table: str
    referred_columns: tuple[str, ...]

    def describe(self) -> str:
        """Return e.g. 'concert(stadium_id) -> stadium(stadium_id)'."""
        return (
            f"{self.table}({', '.join(self.columns)}) -> "
            f"{self.referred_table}({', '.join(self.referred_columns)})"
        )


@dataclass(frozen=True)
class SpiderDatabase:
    """One Spider database: its id, primary keys by table, and foreign keys."""

    db_id: str
    primary_keys: dict[str, tuple[str, ...]]
    foreign_keys: tuple[SpiderForeignKey, ...]


def _read_json(path: Path) -> Any:
    """Read a JSON file; a missing file raises SpiderFetchError."""
    if not path.is_file():
        raise SpiderFetchError(f"{path} not found; run the Spider fetch first")
    return json.loads(path.read_text(encoding="utf-8"))


def _column_names(entry: dict[str, Any]) -> list[tuple[str, str]]:
    """Return (table, column) for each column index; index 0 is Spider's '*'."""
    tables = [name.lower() for name in entry["table_names_original"]]
    return [
        (tables[table_index] if table_index >= 0 else "", column.lower())
        for table_index, column in entry["column_names_original"]
    ]


def _primary_keys(entry: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """Group primary key column indexes by table, in column order."""
    columns = _column_names(entry)
    by_table: dict[str, list[str]] = defaultdict(list)
    for key in entry["primary_keys"]:
        for index in key if isinstance(key, list) else [key]:
            table, column = columns[index]
            by_table[table].append(column)
    return {table: tuple(names) for table, names in by_table.items()}


def group_foreign_keys(
    pairs: list[tuple[tuple[str, str], tuple[str, str]]],
    primary_keys: dict[str, tuple[str, ...]],
) -> tuple[SpiderForeignKey, ...]:
    """Turn (from, to) column pairs into foreign keys.

    Pairs from one table to another whose target columns together form that
    table's composite primary key become one composite key; others stay single.
    """
    by_tables: dict[tuple[str, str], list[ColumnPair]] = defaultdict(list)
    for (table, column), (referred_table, referred) in pairs:
        by_tables[(table, referred_table)].append((column, referred))
    return tuple(
        SpiderForeignKey(
            table,
            tuple(column for column, _ in group),
            referred_table,
            tuple(referred for _, referred in group),
        )
        for (table, referred_table), column_pairs in by_tables.items()
        for group in _key_groups(column_pairs, primary_keys.get(referred_table, ()))
    )


def _key_groups(
    column_pairs: list[ColumnPair], referred_primary_key: tuple[str, ...]
) -> list[list[ColumnPair]]:
    """One group if the pairs cover a composite primary key, else one per pair."""
    referred = [pair[1] for pair in column_pairs]
    distinct = len(set(referred)) == len(referred)
    if (
        len(column_pairs) > 1
        and distinct
        and set(referred) == set(referred_primary_key)
    ):
        order = referred_primary_key.index
        return [sorted(column_pairs, key=lambda pair: order(pair[1]))]
    return [[pair] for pair in column_pairs]


def _database_from_entry(entry: dict[str, Any]) -> SpiderDatabase:
    """Build a SpiderDatabase from one tables.json entry."""
    columns = _column_names(entry)
    primary_keys = _primary_keys(entry)
    pairs = [(columns[a], columns[b]) for a, b in entry["foreign_keys"]]
    return SpiderDatabase(
        entry["db_id"], primary_keys, group_foreign_keys(pairs, primary_keys)
    )


def read_spider_catalog(spider_directory: Path) -> dict[str, SpiderDatabase]:
    """Return db_id -> SpiderDatabase for every database in tables.json."""
    entries = _read_json(spider_directory / TABLES_FILE)
    return {entry["db_id"]: _database_from_entry(entry) for entry in entries}


def dev_database_ids(spider_directory: Path) -> list[str]:
    """Return the sorted ids of the databases the dev split asks questions on."""
    questions = _read_json(spider_directory / DEV_FILE)
    return sorted({question["db_id"] for question in questions})
