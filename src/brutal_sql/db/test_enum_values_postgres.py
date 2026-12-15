"""Enum labels read from the Docker Compose Postgres catalog (never skipped)."""

import dataclasses
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.postgres_fetcher import fetch_schema_tables
from brutal_sql.db.table_metadata import TableMetadata
from brutal_sql.flow import fetch_schema_graph

pytestmark = pytest.mark.postgres

ENUM_SCHEMA = "ant94_enum"
LABELS = ("pending", "shipped", "cancelled")
ENUM_DDL = [
    f"DROP SCHEMA IF EXISTS {ENUM_SCHEMA} CASCADE",
    f"CREATE SCHEMA {ENUM_SCHEMA}",
    f"CREATE TYPE {ENUM_SCHEMA}.order_status AS ENUM "
    "('pending', 'shipped', 'cancelled')",
    f"CREATE TYPE {ENUM_SCHEMA}.blank_first AS ENUM ('', 'set')",
    f"CREATE DOMAIN {ENUM_SCHEMA}.status_domain AS {ENUM_SCHEMA}.order_status",
    f"""CREATE TABLE {ENUM_SCHEMA}.orders (
        id serial PRIMARY KEY,
        status {ENUM_SCHEMA}.order_status NOT NULL,
        past_statuses {ENUM_SCHEMA}.order_status[],
        domain_status {ENUM_SCHEMA}.status_domain,
        marker {ENUM_SCHEMA}.blank_first,
        category text,
        quantity integer)""",
]


@pytest.fixture(scope="module")
def enum_schema(postgres_settings: ConnectionSettings) -> Iterator[ConnectionSettings]:
    """Create an empty schema with an enum-typed column, then drop it.

    Runs only against the local Docker test container. No rows are inserted.
    """
    settings = dataclasses.replace(postgres_settings, schema_name=ENUM_SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in ENUM_DDL:
                connection.exec_driver_sql(statement)
        yield settings
        with engine.begin() as connection:
            connection.exec_driver_sql(ENUM_DDL[0])
    finally:
        engine.dispose()


def orders_table(settings: ConnectionSettings) -> TableMetadata:
    """Return the fetched metadata of the orders table."""
    (table,) = fetch_schema_tables(settings)
    return table


def test_enum_column_gives_labels_in_order(enum_schema: ConnectionSettings) -> None:
    columns = {column.name: column for column in orders_table(enum_schema).columns}
    assert columns["status"].enum_values == LABELS


def test_non_enum_columns_have_no_labels(enum_schema: ConnectionSettings) -> None:
    columns = {column.name: column for column in orders_table(enum_schema).columns}
    for name in ("id", "past_statuses", "domain_status", "category", "quantity"):
        assert columns[name].enum_values == (), name


def test_an_empty_enum_label_is_kept(enum_schema: ConnectionSettings) -> None:
    columns = {column.name: column for column in orders_table(enum_schema).columns}
    assert columns["marker"].enum_values == ("", "set")


def test_labels_reach_the_graph_attribute(enum_schema: ConnectionSettings) -> None:
    graph = fetch_schema_graph(enum_schema)
    attributes = {a.name: a for a in graph.get_node("orders").attributes}
    assert attributes["status"].enum_values == LABELS
    assert attributes["category"].enum_values == ()
    restored = type(graph).from_json(graph.to_json())
    assert restored.get_node("orders").attributes[1].enum_values == LABELS


def test_fetch_reads_only_the_catalog(enum_schema: ConnectionSettings) -> None:
    statements: list[str] = []

    def record(*arguments: object) -> None:
        statements.append(str(arguments[2]))

    event.listen(Engine, "before_cursor_execute", record)
    try:
        table = orders_table(enum_schema)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert table.columns[1].enum_values == LABELS
    assert statements, "the fetch ran no statements"
    assert not [text for text in statements if ENUM_SCHEMA in text or "orders" in text]
