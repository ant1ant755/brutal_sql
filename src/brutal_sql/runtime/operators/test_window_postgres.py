"""The window operator (ANT-103) against hand-written queries in Postgres.

Never skipped: start the database with `docker compose up -d`. joins_shop
checks both kinds and the outer filter; the ant103_window schema adds tied
dates, a NULL date and a NULL partition key, created and dropped here in
the local Docker container.

    visit  customer  seen_on     spent
    1      1         2026-01-01  10      tied with visit 2
    2      1         2026-01-01   5
    3      1         2026-01-11   7
    4      1         NULL         3      no date
    5      NULL      2026-01-05   4      no customer
    6      2         2026-02-01   1
"""

import dataclasses
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.annotated_graph import build_annotated_graph
from brutal_sql.flow.fetch_schema_graph import fetch_schema_graph
from brutal_sql.graph import Graph, draft_annotations
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operators import WindowOperator
from brutal_sql.runtime.operators.test_window import plain

pytestmark = pytest.mark.postgres

WINDOW_SCHEMA = "ant103_window"
WINDOW_DDL = [
    f"DROP SCHEMA IF EXISTS {WINDOW_SCHEMA} CASCADE",
    f"CREATE SCHEMA {WINDOW_SCHEMA}",
    f"CREATE TABLE {WINDOW_SCHEMA}.customer (id integer PRIMARY KEY, name text)",
    f"""CREATE TABLE {WINDOW_SCHEMA}.visits (id integer PRIMARY KEY,
        customer_id integer REFERENCES {WINDOW_SCHEMA}.customer (id),
        seen_on date, spent numeric(10, 2))""",
    f"INSERT INTO {WINDOW_SCHEMA}.customer VALUES (1, 'Ann'), (2, 'Ben')",
    f"""INSERT INTO {WINDOW_SCHEMA}.visits VALUES (2, 1, '2026-01-01', 5),
        (1, 1, '2026-01-01', 10), (3, 1, '2026-01-11', 7), (4, 1, NULL, 3),
        (5, NULL, '2026-01-05', 4), (6, 2, '2026-02-01', 1)""",
]
VISIT_COLUMNS = ("id", "customer_id", "seen_on", "spent")
SHOP_COLUMNS = ("id", "customer_id", "ordered_at", "total_amount")


@pytest.fixture(scope="module")
def window_schema(postgres_settings: ConnectionSettings) -> Iterator[Connection]:
    """Create ant103_window, yield a connection to it, then drop it."""
    settings = dataclasses.replace(postgres_settings, schema_name=WINDOW_SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in WINDOW_DDL:
                connection.exec_driver_sql(statement)
        with engine.connect() as connection:
            yield connection
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(WINDOW_DDL[0])
        engine.dispose()


def visit_annotations(graph: Graph) -> dict[str, Any]:
    """Return the ant103_window annotations: entity tables, "made by"."""
    annotations: dict[str, Any] = draft_annotations(graph)
    for entry in annotations["tables"].values():
        entry["type"] = "entity"
    for entry in annotations["edges"].values():
        entry.update(verb_forward="made by", verb_backward="made", role_name=None)
    return annotations


@pytest.fixture(scope="module")
def visit_graph(
    window_schema: Connection, postgres_settings: ConnectionSettings
) -> Graph:
    settings = dataclasses.replace(postgres_settings, schema_name=WINDOW_SCHEMA)
    annotations = visit_annotations(fetch_schema_graph(settings))
    return build_annotated_graph(settings, annotations)


@pytest.fixture(scope="module")
def shop(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def table_candidate(schema: str, table: str, columns: tuple[str, ...]) -> Candidate:
    """Return a plain candidate of one table of schema."""
    return plain(
        tuple(f"{table}.{column}" for column in columns),
        f'FROM "{schema}"."{table}" AS "{table}"',
    )


def window_by_id(
    graph: Graph, candidate: Candidate, question: str, db: Connection
) -> dict[object, object]:
    """Return {first output column: window value} after the question's window."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    parameters: dict = {"hint": hint, "question": question}
    values = [v for v in extract_values(question, graph) if v.comparison]
    if values:
        parameters["value"] = values[0]
    windowed, bound = WindowOperator(graph).apply_with_values(candidate, parameters)
    filled = fill_candidate(windowed, values=bound)
    rows = db.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    return {row[0]: _number(row[-1]) for row in rows}


def hand_written(db: Connection, sql: str) -> dict[object, object]:
    """Return {first column: last column} of a hand-written query."""
    return {row[0]: _number(row[-1]) for row in db.exec_driver_sql(sql)}


def _number(value: object) -> object:
    """Return value as a float rounded to 4 places if it is a number."""
    return round(float(value), 4) if isinstance(value, (Decimal, float)) else value


def test_time_since_previous_order_per_customer_on_joins_shop(
    shop_graph: Graph, shop: Connection
) -> None:
    orders = table_candidate("joins_shop", "orders", SHOP_COLUMNS)
    question = "orders with time since previous order per customer"
    expected = hand_written(
        shop,
        """SELECT id, EXTRACT(EPOCH FROM ordered_at - LAG(ordered_at) OVER
        (PARTITION BY customer_id ORDER BY ordered_at, id)) / 86400
        FROM joins_shop.orders""",
    )
    assert window_by_id(shop_graph, orders, question, shop) == expected
    assert expected == {10: None, 11: 36.0, 12: None}


def test_running_total_per_customer_on_joins_shop(
    shop_graph: Graph, shop: Connection
) -> None:
    orders = table_candidate("joins_shop", "orders", SHOP_COLUMNS)
    question = "orders with running total of total amount per customer"
    expected = hand_written(
        shop,
        """SELECT id, SUM(total_amount) OVER (PARTITION BY customer_id
        ORDER BY ordered_at, id) FROM joins_shop.orders""",
    )
    assert window_by_id(shop_graph, orders, question, shop) == expected
    assert expected == {10: 7.0, 11: 14.5, 12: 0.0}


def test_more_than_30_days_since_previous_order_keeps_every_order(
    shop_graph: Graph, shop: Connection
) -> None:
    orders = table_candidate("joins_shop", "orders", SHOP_COLUMNS)
    question = "orders with more than 30 days since previous order per customer"
    hint = next(h for h in read_hints(question) if h.operator == "window")
    value = extract_values(question, shop_graph)[0]
    parameters = {"hint": hint, "question": question, "value": value}
    windowed, bound = WindowOperator(shop_graph).apply_with_values(orders, parameters)
    filled = fill_candidate(windowed, values=bound)
    rows = shop.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    assert bound == {}
    assert {row[0]: _number(row[-1]) for row in rows} == {10: None, 11: 36.0, 12: None}


def test_tied_dates_follow_the_primary_key(
    visit_graph: Graph, window_schema: Connection
) -> None:
    visits = table_candidate(WINDOW_SCHEMA, "visits", VISIT_COLUMNS)
    question = "visits with running total of spent per customer"
    got = window_by_id(visit_graph, visits, question, window_schema)
    assert got == {1: 10.0, 2: 15.0, 3: 22.0, 4: None, 5: None, 6: 1.0}


def test_a_date_gap_is_days_and_rows_without_group_or_date_get_null(
    visit_graph: Graph, window_schema: Connection
) -> None:
    visits = table_candidate(WINDOW_SCHEMA, "visits", VISIT_COLUMNS)
    question = "visits with time since previous visit per customer"
    got = window_by_id(visit_graph, visits, question, window_schema)
    assert got == {1: None, 2: 0, 3: 10, 4: None, 5: None, 6: None}


def test_one_window_over_all_rows_puts_null_dates_last(
    visit_graph: Graph, window_schema: Connection
) -> None:
    visits = table_candidate(WINDOW_SCHEMA, "visits", VISIT_COLUMNS)
    question = "visits with running total of spent"
    got = window_by_id(visit_graph, visits, question, window_schema)
    assert got == {1: 10.0, 2: 15.0, 5: 19.0, 3: 26.0, 6: 27.0, 4: None}
