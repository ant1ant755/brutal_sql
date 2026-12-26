"""ANT-124 review round 1: grouped MAX / MIN on 3-table trees, by hand-written SQL.

Never skipped: start the database with `docker compose up -d`. Each version
comes from the operator pipeline and is compared with a hand-written HAVING
query, on the shared rows and again with tie rows added in a transaction
that is rolled back:

* Carol gets order 13 with three items (Alice and Carol tie at 3 items);
  Dan, with no orders, ties with Bob at 0 items;
* order 13 holds Notebook only, so Notebook ties Pen at 2 orders; Stapler,
  never ordered, ties with Lamp at 0 orders.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators.test_compare_grouped_postgres import compared_rows
from brutal_sql.runtime.test_pipeline_postgres import expand

pytestmark = pytest.mark.postgres

S = "joins_shop"
TIES = [
    f"INSERT INTO {S}.orders VALUES (13, 3, '2026-04-01', 14.50)",
    f"INSERT INTO {S}.order_items VALUES (103, 13, 2, 1)",
    f"INSERT INTO {S}.order_items VALUES (104, 13, 2, 1)",
    f"INSERT INTO {S}.order_items VALUES (105, 13, 2, 1)",
    f"INSERT INTO {S}.customer VALUES (4, 'Dan', 'FR')",
    f"INSERT INTO {S}.products VALUES (4, 'Stapler', 'office', 3.00)",
]
ITEMS_PER_CUSTOMER = (
    "customer+order_items+orders[order_items_order_id_fkey:left:orders,"
    "orders_customer_id_fkey:left:customer]/g16/r:customer"
)
ORDERS_PER_PRODUCT = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:left:products]/g34/r:products"
)
INNER_ORDERS_PER_PRODUCT = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:inner:]/g34/r:order_items"
)
CUSTOMER_ITEMS = f"""WITH g AS (SELECT c.name, COUNT(DISTINCT i.id) AS n
    FROM {S}.customer c LEFT JOIN {S}.orders o ON o.customer_id = c.id
    LEFT JOIN {S}.order_items i ON i.order_id = o.id GROUP BY c.name)
    SELECT name, n FROM g WHERE n = (SELECT {{function}}(n) FROM g)"""
PRODUCT_ORDERS = f"""WITH g AS (SELECT p.title, COUNT(DISTINCT o.id) AS n
    FROM {S}.products p LEFT JOIN ({S}.order_items i JOIN {S}.orders o
    ON o.id = i.order_id) ON i.product_id = p.id GROUP BY p.title)
    SELECT title, n FROM g WHERE n = (SELECT {{function}}(n) FROM g)"""
CASES = [
    (
        ITEMS_PER_CUSTOMER,
        "the customer with the most order items",
        CUSTOMER_ITEMS,
        "MAX",
        [("Alice", 3)],
        [("Alice", 3), ("Carol", 3)],
    ),
    (
        ITEMS_PER_CUSTOMER,
        "the customer with the fewest order items",
        CUSTOMER_ITEMS,
        "MIN",
        [("Bob", 0), ("Carol", 0)],
        [("Bob", 0), ("Dan", 0)],
    ),
    (
        ORDERS_PER_PRODUCT,
        "the product with the most orders",
        PRODUCT_ORDERS,
        "MAX",
        [("Pen", 2)],
        [("Notebook", 2), ("Pen", 2)],
    ),
    (
        ORDERS_PER_PRODUCT,
        "the product with the fewest orders",
        PRODUCT_ORDERS,
        "MIN",
        [("Lamp", 0)],
        [("Lamp", 0), ("Stapler", 0)],
    ),
]


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> dict[str, Candidate]:
    built = build_candidates(graph, 3, 2, 1, 1)
    return {candidate.candidate_id: candidate for candidate in built}


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A connection whose changes are always rolled back."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            transaction = open_connection.begin()
            try:
                yield open_connection
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def hand_written(connection: Connection, sql: str, function: str) -> list[tuple]:
    """Return the hand-written query's rows for MAX or MIN, sorted."""
    rows = connection.exec_driver_sql(sql.format(function=function)).fetchall()
    return sorted(tuple(row) for row in rows)


@pytest.mark.parametrize(
    ("name", "question", "sql", "function", "shared", "tied"),
    CASES,
    ids=[case[1] for case in CASES],
)
def test_a_three_table_left_join_count_matches_the_having_query(
    graph: Graph,
    candidates: dict[str, Candidate],
    connection: Connection,
    name: str,
    question: str,
    sql: str,
    function: str,
    shared: list[tuple],
    tied: list[tuple],
) -> None:
    for extra, expected in (([], shared), (TIES, tied)):
        for statement in extra:
            connection.exec_driver_sql(statement)
        assert hand_written(connection, sql, function) == expected
        rows = compared_rows(graph, candidates[name], question, connection)
        assert rows == expected, question


@pytest.mark.parametrize(
    "question",
    ["the product with the most orders", "the product with the fewest orders"],
)
def test_a_three_table_inner_count_gets_no_grouped_version(
    graph: Graph,
    candidates: dict[str, Candidate],
    question: str,
) -> None:
    """An inner-join count has no product with 0 orders, so its extreme is
    left to ORDER BY + LIMIT."""
    versions = expand(graph, question, candidates[INNER_ORDERS_PER_PRODUCT])
    assert all("compare_overall" not in v.operators for v in versions)
    assert "compare_overall" in versions[0].not_applicable
    assert ("order_limit",) in [version.operators for version in versions]
