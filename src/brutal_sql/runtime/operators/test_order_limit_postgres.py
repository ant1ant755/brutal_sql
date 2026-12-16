"""Definition of done for ANT-98: ORDER BY and LIMIT on joins_shop.

Never skipped: start the database with `docker compose up -d`. The tie case
adds a row inside a transaction that is rolled back, so the shared
joins_shop rows stay as they are.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime.operators import AggFillOperator, OrderLimitOperator
from brutal_sql.runtime.operators.test_order_limit import order_parameters

pytestmark = pytest.mark.postgres

CUSTOMER_ORDERS = "customer+orders[orders_customer_id_fkey:inner:]"
TIED_ORDER = "INSERT INTO joins_shop.orders VALUES (13, 3, '2026-04-01', 1.00)"


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, 2, 1, 1, 1)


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


def find(candidates: list[Candidate], tree_key: str, columns: tuple) -> Candidate:
    """Return the candidate of tree_key with exactly these output columns."""
    return next(
        c for c in candidates if c.tree_key == tree_key and c.output_columns == columns
    )


def run(connection: Connection, candidate: Candidate) -> list[tuple]:
    """Run a filled candidate and return its rows."""
    filled = fill_candidate(candidate)
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def test_latest_2_orders_on_joins_shop(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    columns = ("orders.id", "orders.customer_id", "orders.ordered_at")
    orders = find(candidates, "orders[]", columns)
    ordered = OrderLimitOperator(graph).apply(
        orders, order_parameters("latest 2 orders")
    )
    assert ordered.sql_template.endswith(
        '\nORDER BY "orders"."ordered_at" DESC NULLS LAST'
        "\nFETCH FIRST 2 ROWS WITH TIES"
    )
    assert [row[0] for row in run(connection, ordered)] == [12, 11]


def test_customer_with_the_most_orders_returns_all_tied_customers(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    columns = ("customer.id", "count_orders")
    counts = find(candidates, CUSTOMER_ORDERS, columns)
    parameters = order_parameters("customer with the most orders")
    ordered = OrderLimitOperator(graph).apply(counts, parameters)
    assert run(connection, ordered) == [(1, 2)]
    connection.exec_driver_sql(TIED_ORDER)
    assert sorted(run(connection, ordered)) == [(1, 2), (3, 2)]


def test_which_customer_spent_the_most_chains_agg_fill_on_joins_shop(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    by_customer = find(candidates, CUSTOMER_ORDERS, ("customer.id", "agg1"))
    question = "which customer spent the most"
    summed, version = AggFillOperator(graph).apply_all(
        by_customer, {"question": question}
    )[0]
    (hint,) = version.order_hints
    ordered = OrderLimitOperator(graph).apply(
        summed, {"hint": hint, "question": question}
    )
    assert run(connection, ordered) == [(1, Decimal("14.50"))]


def test_most_orders_sorts_only_counts_of_orders_on_joins_shop(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = OrderLimitOperator(graph)
    parameters = order_parameters("customer with the most orders")
    chosen = [
        operator.choose(c, parameters).item.name
        for c in candidates
        if c.is_aggregation and operator.applies_to(c, parameters)
    ]
    assert chosen and set(chosen) == {"count_orders"}
    counts_of_customers = [
        c for c in candidates if "count_customer" in c.output_columns
    ]
    assert counts_of_customers
    assert not any(operator.applies_to(c, parameters) for c in counts_of_customers)
