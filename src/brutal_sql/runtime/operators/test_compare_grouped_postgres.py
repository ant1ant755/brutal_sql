"""Definition of done for ANT-124: a grouped COUNT / AGG at its MAX / MIN.

Never skipped: start the database with `docker compose up -d`. Each version
comes from the operator pipeline and is checked against a hand-written
HAVING query. Tie rows are added in a transaction that is rolled back:
Carol gets a second order (Alice and Carol both have 2), and Dan, a
customer with no orders, ties with Bob at 0.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.test_pipeline_postgres import expand, run, version_with

pytestmark = pytest.mark.postgres

S = "joins_shop"
TIES = [
    f"INSERT INTO {S}.orders VALUES (13, 3, '2026-04-01', 14.50)",
    f"INSERT INTO {S}.customer VALUES (4, 'Dan', 'FR')",
    f"INSERT INTO {S}.order_items VALUES (103, 13, 2, 6)",
]
INNER_NAMES = "customer+orders[orders_customer_id_fkey:inner:]/g13/r:customer"
LEFT_NAMES = "customer+orders[orders_customer_id_fkey:left:customer]/g13/r:customer"
HAVING_COUNT = f"""SELECT c.name, COUNT(o.id) FROM {S}.customer c
    {{join}} JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.name
    HAVING COUNT(o.id) = (SELECT {{function}}(n) FROM (SELECT COUNT(o2.id) AS n
    FROM {S}.customer c2 {{join}} JOIN {S}.orders o2 ON o2.customer_id = c2.id
    GROUP BY c2.name) AS t)"""
MOST = "the customer with the most orders"
FEWEST = "the customer with the fewest orders"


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


def hand_written(connection: Connection, join: str, function: str) -> list[tuple]:
    """Return the hand-written HAVING query's (name, count) rows, sorted."""
    sql = HAVING_COUNT.format(join=join, function=function)
    return sorted(tuple(row) for row in connection.exec_driver_sql(sql).fetchall())


def compared_rows(
    graph: Graph, candidate: Candidate, question: str, connection: Connection
) -> list[tuple]:
    """Return the rows of the pipeline's compare_overall version, sorted."""
    version = version_with(expand(graph, question, candidate), "compare_overall")
    return sorted(tuple(row) for row in run(connection, version))


def test_the_most_orders_matches_the_having_query(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    expected = hand_written(connection, "LEFT", "MAX")
    assert expected == [("Alice", 2)] == hand_written(connection, "", "MAX")
    assert compared_rows(graph, candidates[LEFT_NAMES], MOST, connection) == expected


def test_the_most_orders_keeps_ties(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    for statement in TIES:
        connection.exec_driver_sql(statement)
    expected = hand_written(connection, "LEFT", "MAX")
    assert expected == [("Alice", 2), ("Carol", 2)]
    rows = compared_rows(graph, candidates[LEFT_NAMES], MOST, connection)
    assert rows == expected


def test_the_most_orders_gives_both_max_and_order_by_versions(
    graph: Graph, candidates: dict[str, Candidate]
) -> None:
    """ANT-105 DoD 3: one "= MAX" version and one ORDER BY + LIMIT version."""
    versions = expand(graph, MOST, candidates[LEFT_NAMES])
    operators = [version.operators for version in versions]
    assert ("compare_overall",) in operators and ("order_limit",) in operators
    maximum = version_with(versions, "compare_overall")
    assert maximum.steps[0].matched_text == ("the most",)
    assert "SELECT MAX(" in maximum.candidate.sql_template


def test_the_fewest_orders_matches_the_having_query_with_ties(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    expected = hand_written(connection, "LEFT", "MIN")
    assert expected == [("Bob", 0)]
    left = candidates[LEFT_NAMES]
    assert compared_rows(graph, left, FEWEST, connection) == expected
    for statement in TIES:
        connection.exec_driver_sql(statement)
    tied = hand_written(connection, "LEFT", "MIN")
    assert tied == [("Bob", 0), ("Dan", 0)]
    assert compared_rows(graph, left, FEWEST, connection) == tied


@pytest.mark.parametrize("question", [MOST, FEWEST])
def test_a_count_does_not_apply_where_customers_with_no_orders_are_lost(
    graph: Graph, candidates: dict[str, Candidate], question: str
) -> None:
    """An inner-join count has no group with 0 orders: ORDER BY + LIMIT
    answers it, and compare_overall is listed as not applicable."""
    versions = expand(graph, question, candidates[INNER_NAMES])
    assert all("compare_overall" not in v.operators for v in versions)
    assert "compare_overall" in versions[0].not_applicable
    assert ("order_limit",) in [version.operators for version in versions]


def test_a_filled_sum_matches_the_having_query(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    """A 3-table tree: total quantity per product title, its MAX, with a tie."""
    name = (
        "order_items+orders+products[order_items_order_id_fkey:inner:,"
        "order_items_product_id_fkey:inner:]/g36/r:order_items"
    )
    question = "the product with the highest total quantity"
    sql = f"""SELECT p.title, SUM(i.quantity) FROM {S}.order_items i
        JOIN {S}.products p ON p.id = i.product_id GROUP BY p.title
        HAVING SUM(i.quantity) = (SELECT MAX(q) FROM (SELECT SUM(quantity) AS q
        FROM {S}.order_items GROUP BY product_id) AS t)"""
    versions = expand(graph, question, candidates[name])
    summed = version_with(versions, "agg_fill", "compare_overall")
    for extra, expected in (([], [("Pen", 7)]), (TIES, [("Notebook", 7), ("Pen", 7)])):
        for statement in extra:
            connection.exec_driver_sql(statement)
        by_hand = sorted(tuple(r) for r in connection.exec_driver_sql(sql).fetchall())
        assert by_hand == expected
        assert sorted(tuple(row) for row in run(connection, summed)) == expected
