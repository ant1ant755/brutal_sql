"""Load Spider SQLite databases into Postgres, one schema spider_<db_id> each.

Run against the local Docker test database only (each schema is dropped and
recreated)::

    set -a; source .env; set +a
    poetry run python -m brutal_sql.benchmark.spider.load_postgres [--all]

Primary and foreign keys come from tables.json and are added after the rows.
A key Postgres refuses is logged and listed in the report; the rest of the
database still loads.
"""

import argparse
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.benchmark.environment import settings_from_environment
from brutal_sql.benchmark.spider.column_types import choose_table_types, convert_value
from brutal_sql.benchmark.spider.fetch import DEFAULT_DATA_DIRECTORY
from brutal_sql.benchmark.spider.spider_catalog import (
    SpiderDatabase,
    dev_database_ids,
    read_spider_catalog,
)
from brutal_sql.benchmark.spider.sqlite_reader import SqliteTable, read_sqlite_tables
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.errors import ProcessingError, SanitizedDriverError
from brutal_sql.logging_config import configure_logging

logger = logging.getLogger(__name__)
SPIDER_DIRECTORY = DEFAULT_DATA_DIRECTORY / "spider_data"
SCHEMA_PREFIX = "spider_"


@dataclass(frozen=True)
class FailedKey:
    """A key Postgres refused, with its reason."""

    key: str
    reason: str


@dataclass(frozen=True)
class LoadReport:
    """What loading one Spider database did."""

    db_id: str
    tables: int
    rows: int
    keys_added: int
    failed_keys: tuple[FailedKey, ...]
    type_changes: tuple[str, ...]


def quote_identifier(name: str) -> str:
    """Return name as a quoted Postgres identifier."""
    return '"' + name.replace('"', '""') + '"'


def execute_statement(connection: Connection, statement: str) -> None:
    """Run a statement without parameters; % is escaped for the driver."""
    connection.exec_driver_sql(statement.replace("%", "%%"))


def schema_name_for(db_id: str) -> str:
    """Return the Postgres schema name for a Spider db_id."""
    return SCHEMA_PREFIX + db_id.lower()


def _converted_rows(table: SqliteTable, types: list[str]) -> list[tuple]:
    """Return rows with every value converted to its column's Postgres type."""
    return [
        tuple(convert_value(value, kind) for value, kind in zip(row, types))
        for row in table.rows
    ]


def copy_table(
    connection: Connection, schema: str, table: SqliteTable, types: list[str]
) -> None:
    """Create one table in schema with the given column types and copy its rows."""
    target = f"{quote_identifier(schema)}.{quote_identifier(table.name)}"
    names = [quote_identifier(column) for column, _ in table.columns]
    definitions = ", ".join(f"{n} {t}" for n, t in zip(names, types))
    execute_statement(connection, f"CREATE TABLE {target} ({definitions})")
    if table.rows:
        # Escape % in names: the driver treats it as a placeholder marker.
        escaped_target = target.replace("%", "%%")
        escaped_names = ", ".join(name.replace("%", "%%") for name in names)
        placeholders = ", ".join(["%s"] * len(names))
        connection.exec_driver_sql(
            f"INSERT INTO {escaped_target} ({escaped_names}) VALUES ({placeholders})",
            _converted_rows(table, types),
        )


def _qualified(schema: str, table: str) -> str:
    """Return "schema"."table"."""
    return f"{quote_identifier(schema)}.{quote_identifier(table)}"


def _column_list(names: tuple[str, ...]) -> str:
    """Return a comma-separated list of quoted column names."""
    return ", ".join(quote_identifier(name) for name in names)


def _key_statements(schema: str, database: SpiderDatabase) -> list[tuple[str, str]]:
    """Return (key description, ALTER TABLE statement) for every key, PKs first."""
    statements = [
        (
            f"primary key {name}({', '.join(key)})",
            f"ALTER TABLE {_qualified(schema, name)} "
            f"ADD PRIMARY KEY ({_column_list(key)})",
        )
        for name, key in sorted(database.primary_keys.items())
    ]
    for key in database.foreign_keys:
        referred = _qualified(schema, key.referred_table)
        statement = (
            f"ALTER TABLE {_qualified(schema, key.table)} "
            f"ADD FOREIGN KEY ({_column_list(key.columns)}) "
            f"REFERENCES {referred} ({_column_list(key.referred_columns)})"
        )
        statements.append((f"foreign key {key.describe()}", statement))
    return statements


def _error_reason(error: SQLAlchemyError, settings: ConnectionSettings) -> str:
    """Return the first line of the driver's message for a refused statement.

    Masked: a connection-level failure names the database user, and this
    text is logged and printed in the report.
    """
    reason = str(getattr(error, "orig", error)).strip().splitlines()[0]
    return mask_credentials(reason, settings)


def add_keys(
    connection: Connection,
    schema: str,
    database: SpiderDatabase,
    settings: ConnectionSettings,
) -> tuple[int, list[FailedKey]]:
    """Add every key, each in its own savepoint; return (added, failed keys)."""
    added, failed = 0, []
    for description, statement in _key_statements(schema, database):
        try:
            with connection.begin_nested():
                execute_statement(connection, statement)
            added += 1
        except SQLAlchemyError as error:
            # Logged and reported: the tables and rows are loaded; only this key
            # is missing, and the report lists it with Postgres's reason.
            reason = _error_reason(error, settings)
            logger.warning("%s: %s not added: %s", schema, description, reason)
            failed.append(FailedKey(description, reason))
    return added, failed


def load_spider_database(
    connection: Connection,
    database: SpiderDatabase,
    sqlite_path: Path,
    settings: ConnectionSettings,
) -> LoadReport:
    """Recreate schema spider_<db_id> from a SQLite file and add its keys.

    Destructive: run it only against the local Docker test database.
    """
    tables = read_sqlite_tables(sqlite_path)
    schema = schema_name_for(database.db_id)
    execute_statement(
        connection, f"DROP SCHEMA IF EXISTS {quote_identifier(schema)} CASCADE"
    )
    execute_statement(connection, f"CREATE SCHEMA {quote_identifier(schema)}")
    types, type_changes = choose_table_types(tables, database)
    for table in tables:
        copy_table(connection, schema, table, types[table.name])
    added, failed = add_keys(connection, schema, database, settings)
    return LoadReport(
        database.db_id,
        len(tables),
        sum(len(table.rows) for table in tables),
        added,
        tuple(failed),
        tuple(type_changes),
    )


def _load_one(
    settings: ConnectionSettings, database: SpiderDatabase, sqlite_path: Path
) -> LoadReport:
    """Load one database in its own transaction; wrap driver errors, masked."""
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            return load_spider_database(connection, database, sqlite_path, settings)
    except SQLAlchemyError as error:
        detail = mask_credentials(str(error), settings)
        cause = SanitizedDriverError(f"{type(error).__name__}: {detail}")
        raise ProcessingError(
            f"loading Spider database {database.db_id!r} into "
            f"{settings.describe_database()} failed: {detail}"
        ) from cause
    finally:
        engine.dispose()


def load_spider(
    settings: ConnectionSettings,
    spider_directory: Path = SPIDER_DIRECTORY,
    all_databases: bool = False,
) -> list[LoadReport]:
    """Load the dev split's databases (or all of them) and return the reports."""
    catalog = read_spider_catalog(spider_directory)
    db_ids = sorted(catalog) if all_databases else dev_database_ids(spider_directory)
    reports = []
    for db_id in db_ids:
        sqlite_path = spider_directory / "database" / db_id / f"{db_id}.sqlite"
        reports.append(_load_one(settings, catalog[db_id], sqlite_path))
        logger.info("Loaded %s", db_id)
    return reports


def format_report(reports: list[LoadReport]) -> str:
    """Return a readable per-database summary, listing every failed key."""
    lines = []
    for report in reports:
        lines.append(
            f"{report.db_id}: {report.tables} tables, {report.rows} rows, "
            f"{report.keys_added} keys added, {len(report.failed_keys)} keys failed"
        )
        lines.extend(f"  FAILED {f.key}: {f.reason}" for f in report.failed_keys)
        lines.extend(f"  type {item}" for item in report.type_changes)
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> None:
    """Command line entry point: load Spider into the local Postgres."""
    parser = argparse.ArgumentParser(description="Load Spider into Postgres.")
    parser.add_argument("--all", action="store_true", help="all databases, not dev")
    parser.add_argument("--data-dir", type=Path, default=SPIDER_DIRECTORY)
    options = parser.parse_args(arguments)
    configure_logging()
    settings = settings_from_environment(os.environ)
    reports = load_spider(settings, options.data_dir, options.all)
    print(format_report(reports))


if __name__ == "__main__":
    main()
