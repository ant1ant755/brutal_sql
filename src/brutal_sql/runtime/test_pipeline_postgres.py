"""Definition of done for ANT-105: the operator pipeline on joins_shop.

Never skipped: start the database with `docker compose up -d`. Each version
the pipeline gives is run and compared with a hand-written query. Extra
rows are added inside a transaction that is rolled back, so the shared
joins_shop rows stay as they are.
"""

from collections.abc import Iterator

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
ITEM_TREE = (
    "order_items+orders+products[order_items_order_id_fkey:inner:,"
    "order_items_product_id_fkey:inner:]"
)
EXTRA_ORDERS = [
    f"INSERT INTO {S}.orders VALUES (14, 1, '2025-12-01', 9.00)",
    f"INSERT INTO {S}.orders VALUES (15, 1, '2026-03-01', 2.00)",
]
"""Customer 1 gets an older order above 5 and a newest order below 5, so
WHERE before top-N keeps 11 and 10, and top-N before WHERE would keep 11."""
EXTRA_ITEMS = [
    f"INSERT INTO {S}.order_items VALUES (103, 11, 2, 3)",
    f"INSERT INTO {S}.order_items VALUES (104, 12, 2, 2)",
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


def expand(graph: Graph, question: str, *candidates: Candidate) -> list[Version]:
    """Return the pipeline's versions of the candidates, ranked as given."""
    hints = read_hints(question)
    values = extract_values(question, graph, hints)
    found = [Match(c, 0.5, rank) for rank, c in enumerate(candidates, start=1)]
    return expand_candidates(question, found, hints, values, graph=graph)


def version_with(versions: list[Version], *operators: str) -> Version:
    """Return the only version with exactly these operators, in this order."""
    (found,) = [version for version in versions if version.operators == operators]
    return found


def run(connection: Connection, version: Version) -> list[tuple]:
    """Fill the version's slots with its bound values and return its rows."""
    filled = fill_candidate(version.candidate, values=dict(version.bound_values))
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def first_column(connection: Connection, sql: str) -> list[object]:
    """Return the first column of a hand-written query's rows, sorted."""
    return sorted(row[0] for row in connection.exec_driver_sql(sql).fetchall())


def test_where_then_top_n_matches_hand_written_sql(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    for statement in EXTRA_ORDERS:
        connection.exec_driver_sql(statement)
    question = "latest 2 orders per customer with total amount more than 5"
    orders = candidates["orders[]/v3/r:orders"]
    ranked = version_with(expand(graph, question, orders), "where", "top_n_per_group")
    expected = first_column(
        connection,
        f"""SELECT id FROM (SELECT o.id, ROW_NUMBER() OVER (PARTITION BY
        o.customer_id ORDER BY o.ordered_at DESC NULLS LAST) AS rn
        FROM {S}.orders o WHERE o.total_amount > 5) t WHERE rn <= 2""",
    )
    assert expected == [10, 11]
    assert sorted(row[0] for row in run(connection, ranked)) == expected


COUNT_BY_NAME = f"""SELECT c.name, COUNT(DISTINCT o.id) FROM {S}.customer c
JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.name
ORDER BY 2 DESC FETCH FIRST 1 ROWS WITH TIES"""
MAX_BY_NAME = f"""SELECT c.name, MAX(o.total_amount) FROM {S}.customer c
JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.name"""


def all_rows(connection: Connection, sql: str) -> list[tuple]:
    """Return a hand-written query's rows, sorted."""
    return sorted(connection.exec_driver_sql(sql).fetchall())


def test_the_most_orders_gives_the_order_by_limit_version(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    """DoD 3, ORDER BY + LIMIT half. The MAX-over-the-count reading ("= MAX"
    on the grouped count) is deferred: compare_overall refuses aggregation
    candidates, so it is tried and listed as not applicable. The AGG fill
    MAX version below is MAX(total_amount) per customer, another question."""
    counted = candidates[f"{CUSTOMER_ORDERS}/g13/r:customer"]
    amounts = candidates[f"{CUSTOMER_ORDERS}/g14/r:customer"]
    versions = expand(graph, "the customer with the most orders", counted, amounts)
    ordered = version_with(versions, "order_limit")
    assert ordered.base.candidate == counted
    assert ordered.steps[0].matched_text == ("the most",)
    assert run(connection, ordered) == all_rows(connection, COUNT_BY_NAME)
    assert all_rows(connection, COUNT_BY_NAME)[0][0] == "Alice"
    bare = version_with([v for v in versions if v.base.candidate == counted])
    assert "compare_overall" in bare.not_applicable
    maximum = next(v for v in versions if v.steps and v.steps[0].variant == "max")
    assert maximum.operators == ("agg_fill",)
    assert maximum.steps[0].matched_text == ("the most",)
    assert sorted(run(connection, maximum)) == all_rows(connection, MAX_BY_NAME)


def test_a_three_table_tree_filters_then_orders(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    for statement in EXTRA_ITEMS:
        connection.exec_driver_sql(statement)
    question = "top 2 order items by quantity with unit price more than 2"
    items = candidates[f"{ITEM_TREE}/v11/r:order_items"]
    found = version_with(expand(graph, question, items), "where", "order_limit")
    expected = first_column(
        connection,
        f"""SELECT i.id FROM {S}.order_items i JOIN {S}.orders o ON o.id = i.order_id
        JOIN {S}.products p ON p.id = i.product_id WHERE p.unit_price > 2
        ORDER BY i.quantity DESC NULLS LAST FETCH FIRST 2 ROWS WITH TIES""",
    )
    assert expected == [103, 104]
    assert sorted(row[0] for row in run(connection, found)) == expected


def test_union_pairs_two_matches_and_records_both(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    ordered = candidates[
        "customer+orders[orders_customer_id_fkey:semi:customer]/v0/r:customer"
    ]
    complained = candidates[
        "complaints+customer[complaints_customer_id_fkey:semi:customer]/v0/r:customer"
    ]
    question = "customers who placed an order or made a complaint"
    versions = expand(graph, question, ordered, complained)
    union = version_with(versions, "union")
    assert union.bases[0].candidate == ordered
    assert union.bases[1].candidate == complained
    assert union.steps[0].matched_text == ("or",)
    assert sorted(row[0] for row in run(connection, union)) == [1, 2, 3]
    assert [version.operators for version in versions][-1] == ("union",)


def test_a_running_total_filter_goes_to_the_window_not_to_where(
    graph: Graph, candidates: dict[str, Candidate], connection: Connection
) -> None:
    question = "running total of total amount per customer is more than 10"
    orders = candidates["orders[]/v3/r:orders"]
    versions = expand(graph, question, orders)
    assert all("where" not in version.operators for version in versions)
    filtered = next(v for v in versions if v.bound_values)
    assert filtered.operators == ("window",)
    assert filtered.steps[0].matched_text[-2:] == ("more than", "10")
    expected = first_column(
        connection,
        f"""SELECT id FROM (SELECT o.id, SUM(o.total_amount) OVER (PARTITION BY
        o.customer_id ORDER BY o.ordered_at, o.id) AS running FROM {S}.orders o)
        t WHERE running > 10""",
    )
    assert expected == [11]
    assert sorted(row[0] for row in run(connection, filtered)) == expected


def test_a_number_of_days_never_filters_where_or_the_date_gap(
    graph: Graph, candidates: dict[str, Candidate]
) -> None:
    question = "orders more than 30 days since previous order per customer"
    dated = candidates["orders[]/v1/r:orders"]
    versions = expand(graph, question, dated)
    assert [version.operators for version in versions] == [(), ("window",)]
    assert all(not version.bound_values for version in versions)
