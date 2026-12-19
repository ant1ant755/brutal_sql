"""Composed pipeline versions equal hand-written SQL on joins_shop (ANT-105).

Never skipped: start the database with `docker compose up -d`. Each case
runs the pipeline on one fixed candidate (one, two and three-table trees),
takes the only version with the expected operators, in order, and compares
its rows with a hand-written query. Extra orders and order items are added
inside a transaction that is rolled back, so each filter and limit cuts
something:

* orders 10 (7.00), 11 (7.50), 12 (0.00), 14 (9.00), 15 (2.00), 16 (8.00);
  the average total amount is 5.58; Alice's orders sum to 25.50, Carol's
  to 8.00 and Bob has none;
* order items 100 to 104: unit price above 2 only for product 2 (101, 103,
  104); the average quantity is 2.6.

AGG fill + compare_overall cannot compose: compare_overall refuses an
aggregation candidate (ANT-100), so no such case is listed.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.pipeline import expand_candidates
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.scoring.retrieve import Match

pytestmark = pytest.mark.postgres

S = "joins_shop"
CUSTOMER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]"
ITEMS = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:inner:]/v11/r:order_items"
)
ITEM_JOINS = f"""{S}.order_items i JOIN {S}.orders o ON o.id = i.order_id
JOIN {S}.products p ON p.id = i.product_id"""
EXTRA_ROWS = [
    f"""INSERT INTO {S}.orders VALUES (14, 1, '2025-12-01', 9.00),
    (15, 1, '2026-03-01', 2.00), (16, 3, '2026-04-01', 8.00)""",
    f"INSERT INTO {S}.order_items VALUES (103, 11, 2, 3), (104, 12, 2, 2)",
]
AVERAGE = f"(SELECT AVG(total_amount) FROM {S}.orders)"
CASES = {
    "top 3 orders by total amount above average": (
        "orders[]/v3/r:orders",
        ("order_limit", "compare_overall"),
        f"""SELECT id FROM {S}.orders WHERE total_amount > {AVERAGE}
        ORDER BY total_amount DESC NULLS LAST FETCH FIRST 3 ROWS WITH TIES""",
        "orders.id",
    ),
    "orders with total amount above average placed after 2026-01-01": (
        "orders[]/v3/r:orders",
        ("where", "compare_overall"),
        f"""SELECT id FROM {S}.orders WHERE ordered_at >= DATE '2026-01-02'
        AND total_amount > {AVERAGE}""",
        "orders.id",
    ),
    "latest 2 orders per customer with total amount more than 5": (
        f"{CUSTOMER_ORDERS}/v10/r:orders",
        ("where", "top_n_per_group"),
        f"""SELECT id FROM (SELECT o.id, ROW_NUMBER() OVER (PARTITION BY
        o.customer_id ORDER BY o.ordered_at DESC NULLS LAST) AS rn
        FROM {S}.customer c JOIN {S}.orders o ON o.customer_id = c.id
        WHERE o.total_amount > 5) t WHERE rn <= 2""",
        "orders.id",
    ),
    "the customer with the highest total amount": (
        f"{CUSTOMER_ORDERS}/g14/r:customer",
        ("agg_fill", "order_limit"),
        f"""SELECT c.name, SUM(o.total_amount) FROM {S}.customer c
        JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.name
        ORDER BY 2 DESC NULLS LAST FETCH FIRST 1 ROWS WITH TIES""",
        None,
    ),
    "customers with total amount more than 10": (
        f"{CUSTOMER_ORDERS}/g14/r:customer",
        ("where", "agg_fill"),
        f"""SELECT c.name, SUM(o.total_amount) FROM {S}.customer c
        JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.name
        HAVING SUM(o.total_amount) > 10""",
        None,
    ),
    "share of total amount by country": (
        f"{CUSTOMER_ORDERS}/g7/r:customer",
        ("agg_fill", "ratio"),
        f"""SELECT c.country, SUM(o.total_amount) / SUM(SUM(o.total_amount))
        OVER () FROM {S}.customer c JOIN {S}.orders o ON o.customer_id = c.id
        GROUP BY c.country""",
        None,
    ),
    "top 1 order items by quantity per order with unit price more than 2": (
        ITEMS,
        ("where", "top_n_per_group"),
        f"""SELECT id FROM (SELECT i.id, ROW_NUMBER() OVER (PARTITION BY
        i.order_id ORDER BY i.quantity DESC NULLS LAST) AS rn FROM {ITEM_JOINS}
        WHERE p.unit_price > 2) t WHERE rn <= 1""",
        "order_items.id",
    ),
    "order items with quantity above average and unit price more than 2": (
        ITEMS,
        ("where", "compare_overall"),
        f"""SELECT i.id FROM {ITEM_JOINS} WHERE p.unit_price > 2
        AND i.quantity > (SELECT AVG(quantity) FROM {S}.order_items)""",
        "order_items.id",
    ),
}
"""Question -> (candidate id, operators, hand-written SQL, compared column).

With no column, whole rows are compared."""
EXPECTED_KEYS = {
    "top 3 orders by total amount above average": [11, 14, 16],
    "orders with total amount above average placed after 2026-01-01": [10, 11, 16],
    "latest 2 orders per customer with total amount more than 5": [10, 11, 16],
    "top 1 order items by quantity per order with unit price more than 2": [
        101,
        103,
        104,
    ],
    "order items with quantity above average and unit price more than 2": [103],
}
"""The keys the hand-written queries give, so each case is known to cut."""
EXPECTED_ROWS = {
    "the customer with the highest total amount": [("Alice", Decimal("25.50"))],
    "customers with total amount more than 10": [("Alice", Decimal("25.50"))],
    "share of total amount by country": [
        ("DE", Decimal("0.238805970")),
        ("UK", Decimal("0.761194030")),
    ],
}
"""The rows of the whole-row cases. Without its last operator each case
gives other rows: Carol (8.00) is kept, or sums instead of shares."""


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> dict[str, Candidate]:
    built = build_candidates(graph, 3, 2, 1, 1)
    return {candidate.candidate_id: candidate for candidate in built}


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection with the extra rows, always rolled back."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            transaction = open_connection.begin()
            try:
                for statement in EXTRA_ROWS:
                    open_connection.exec_driver_sql(statement)
                yield open_connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def composed(graph: Graph, question: str, candidate: Candidate) -> list[Version]:
    """Return the pipeline's versions of one candidate for the question."""
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    found = [Match(candidate, 0.5, 1)]
    return expand_candidates(question, found, hints, values, graph=graph)


def rows_of(version: Version, connection: Connection, column: str | None) -> list:
    """Return the version's rows (or one column of them), sorted and rounded."""
    filled = fill_candidate(version.candidate, values=dict(version.bound_values))
    rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    if column is not None:
        index = version.candidate.output_columns.index(column)
        return sorted(row[index] for row in rows)
    return sorted(tuple(map(rounded, row)) for row in rows)


def rounded(value: object) -> object:
    """Return a Decimal rounded to 9 places; any other value as it is."""
    return round(value, 9) if isinstance(value, Decimal) else value


@pytest.mark.parametrize("question", sorted(CASES))
def test_composed_version_equals_hand_written_sql(
    graph: Graph,
    candidates: dict[str, Candidate],
    connection: Connection,
    question: str,
) -> None:
    candidate_id, operators, sql, column = CASES[question]
    versions = composed(graph, question, candidates[candidate_id])
    (version,) = [v for v in versions if v.operators == operators]
    expected_rows = connection.exec_driver_sql(sql).fetchall()
    if column is None:
        expected = sorted(tuple(map(rounded, row)) for row in expected_rows)
        assert expected == EXPECTED_ROWS[question]
    else:
        expected = sorted(row[0] for row in expected_rows)
        assert expected == EXPECTED_KEYS[question]
    assert rows_of(version, connection, column) == expected
