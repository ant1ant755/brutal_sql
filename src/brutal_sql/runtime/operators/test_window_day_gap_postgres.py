"""The day-gap filter (ANT-122) against hand-written queries in Postgres.

Never skipped: start the database with `docker compose up -d`. joins_shop
checks the per-customer and the overall gap; the ant122_day_gap schema,
created and dropped here in the local Docker container, adds tied times,
gaps of exactly 30 days, a NULL time and a NULL customer:

    visit  customer  seen_at                 gap per customer
    1      1         2026-01-01              first
    2      1         2026-01-01              0 (tied with 1, after it by id)
    3      1         visit 2 + 30 days       30 exactly
    4      1         visit 3 + 30.5 days     30.5
    5      2         2026-01-10              first
    6      2         NULL                    no time
    7      NULL      2026-03-01              no customer
    8      2         visit 5 + 29 days       29

Over all visits (no customer) the order is 1, 2, 5, 3, 8, 7, 4, 6, with
gaps 0, 9, 21, 8, 21 and 1.5 days.
"""

import dataclasses
from collections.abc import Iterator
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
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP

pytestmark = pytest.mark.postgres

SCHEMA = "ant122_day_gap"
DAY = "* INTERVAL '1 second'"
DDL = [
    f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE",
    f"CREATE SCHEMA {SCHEMA}",
    f"CREATE TABLE {SCHEMA}.customer (id integer PRIMARY KEY, name text)",
    f"""CREATE TABLE {SCHEMA}.visits (id integer PRIMARY KEY,
        customer_id integer REFERENCES {SCHEMA}.customer (id),
        seen_at timestamptz)""",
    f"INSERT INTO {SCHEMA}.customer VALUES (1, 'Ann'), (2, 'Ben')",
    f"""INSERT INTO {SCHEMA}.visits VALUES
        (2, 1, TIMESTAMPTZ '2026-01-01'), (1, 1, TIMESTAMPTZ '2026-01-01'),
        (3, 1, TIMESTAMPTZ '2026-01-01' + 2592000 {DAY}),
        (4, 1, TIMESTAMPTZ '2026-01-01' + (2592000 + 2635200) {DAY}),
        (5, 2, TIMESTAMPTZ '2026-01-10'), (6, 2, NULL),
        (7, NULL, TIMESTAMPTZ '2026-03-01'),
        (8, 2, TIMESTAMPTZ '2026-01-10' + 2505600 {DAY})""",
]
COLUMNS = ("visits.id", "visits.customer_id", "visits.seen_at")
VISITS = plain(COLUMNS, f'FROM "{SCHEMA}"."visits" AS "visits"')
ORDERS = plain(
    ("orders.id", "orders.customer_id", "orders.ordered_at"),
    'FROM "joins_shop"."orders" AS "orders"',
)
GAP = """SELECT id FROM (SELECT id, EXTRACT(EPOCH FROM seen_at - LAG(seen_at)
    OVER ({over}ORDER BY seen_at, id)) / 86400 AS gap
    FROM {schema}.visits{where}) AS t WHERE gap {condition}"""


@pytest.fixture(scope="module")
def day_gap_schema(postgres_settings: ConnectionSettings) -> Iterator[Connection]:
    """Create ant122_day_gap, yield a connection to it, then drop it."""
    settings = dataclasses.replace(postgres_settings, schema_name=SCHEMA)
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in DDL:
                connection.exec_driver_sql(statement)
        with engine.connect() as connection:
            yield connection
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(DDL[0])
        engine.dispose()


@pytest.fixture(scope="module")
def visit_graph(
    day_gap_schema: Connection, postgres_settings: ConnectionSettings
) -> Graph:
    settings = dataclasses.replace(postgres_settings, schema_name=SCHEMA)
    annotations: dict[str, Any] = draft_annotations(fetch_schema_graph(settings))
    for entry in annotations["tables"].values():
        entry["type"] = "entity"
    for entry in annotations["edges"].values():
        entry.update(verb_forward="made by", verb_backward="made", role_name=None)
    return build_annotated_graph(settings, annotations)


@pytest.fixture(scope="module")
def shop(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def filtered_ids(
    graph: Graph, candidate: Candidate, question: str, db: Connection
) -> list[int]:
    """Return the first column of the candidate with the question's day gap."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    value = extract_values(question, graph)[0]
    parameters = {"hint": hint, "question": question, DAY_GAP: value}
    windowed, values = WindowOperator(graph).apply_with_values(candidate, parameters)
    filled = fill_candidate(windowed, values=values)
    assert str(value.value) not in filled.sql
    rows = db.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    return sorted(row[0] for row in rows)


def hand_written(db: Connection, sql: str) -> list[int]:
    """Return the first column of a hand-written query, sorted."""
    return sorted(row[0] for row in db.exec_driver_sql(sql).fetchall())


PER_CUSTOMER_CASES = [
    ("more than", "> 30", [4]),
    ("at least", ">= 30", [3, 4]),
    ("less than", "< 30", [2, 8]),
    ("at most", "<= 30", [2, 3, 8]),
]


@pytest.mark.parametrize(("words", "condition", "expected"), PER_CUSTOMER_CASES)
def test_per_customer_gaps_on_the_boundary_and_ties(
    visit_graph: Graph,
    day_gap_schema: Connection,
    words: str,
    condition: str,
    expected: list[int],
) -> None:
    question = f"visits {words} 30 days after their previous visit per customer"
    hand = GAP.format(
        over="PARTITION BY customer_id ",
        schema=SCHEMA,
        where=" WHERE customer_id IS NOT NULL",
        condition=condition,
    )
    assert hand_written(day_gap_schema, hand) == expected
    assert filtered_ids(visit_graph, VISITS, question, day_gap_schema) == expected


@pytest.mark.parametrize(
    ("words", "number", "condition", "expected"),
    [("more than", 20, "> 20", [3, 7]), ("at most", 9, "<= 9", [2, 4, 5, 8])],
)
def test_one_window_over_all_visits_puts_the_null_time_last(
    visit_graph: Graph,
    day_gap_schema: Connection,
    words: str,
    number: int,
    condition: str,
    expected: list[int],
) -> None:
    question = f"visits {words} {number} days since the previous visit"
    hand = GAP.format(over="", schema=SCHEMA, where="", condition=condition)
    assert hand_written(day_gap_schema, hand) == expected
    assert filtered_ids(visit_graph, VISITS, question, day_gap_schema) == expected


def test_joins_shop_orders_more_than_30_days_after_the_previous_order(
    shop_graph: Graph, shop: Connection
) -> None:
    per_customer = (
        "orders placed more than 30 days after their previous order per customer"
    )
    assert filtered_ids(shop_graph, ORDERS, per_customer, shop) == [11]
    overall = "orders placed more than 30 days after the previous order"
    assert filtered_ids(shop_graph, ORDERS, overall, shop) == [11, 12]
    hand = """SELECT id FROM (SELECT id, ordered_at - LAG(ordered_at) OVER (
        ORDER BY ordered_at, id) AS gap FROM joins_shop.orders) AS t
        WHERE gap > INTERVAL '30 days'"""
    assert hand_written(shop, hand) == [11, 12]
