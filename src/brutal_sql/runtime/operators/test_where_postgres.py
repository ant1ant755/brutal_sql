"""Definition of done for ANT-96: WHERE and HAVING filters on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, 1, 2, 1, 1)


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def find(candidates: list[Candidate], *output_columns: str) -> Candidate:
    """Return the orders[] candidate with exactly these output columns."""
    return next(
        c
        for c in candidates
        if c.tree_key == "orders[]" and c.output_columns == output_columns
    )


def run_filtered(
    graph: Graph, connection: Connection, candidate: Candidate, question: str
) -> tuple[Candidate, list[tuple]]:
    """Apply WHERE for the question's first value, run it, return the rows."""
    operator = WhereOperator(graph)
    value = extract_values(question, graph)[0]
    parameters = {"value": value, "question": question}
    filtered = operator.apply(candidate, parameters)
    filled = fill_candidate(
        filtered, values=operator.bound_values(candidate, parameters)
    )
    rows = connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()
    return filtered, sorted(tuple(row) for row in rows)


def test_total_amount_more_than_100_on_joins_shop(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders.id", "orders.customer_id", "orders.total_amount")
    question = "orders with total amount more than 100"
    filtered, rows = run_filtered(graph, connection, orders, question)
    assert filtered.sql_template.endswith(
        '\nWHERE "orders"."total_amount" {op1} {value1}'
    )
    operator = WhereOperator(graph)
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    values = operator.bound_values(orders, parameters)
    assert values == {"value1": 100}
    filled = fill_candidate(filtered, values=values)
    assert filled.sql.endswith('WHERE "orders"."total_amount" > %(value1)s')
    assert rows == []


def test_total_amount_more_than_7_returns_order_11(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders.id", "orders.customer_id", "orders.total_amount")
    _, rows = run_filtered(
        graph, connection, orders, "orders with total amount more than 7"
    )
    assert [row[0] for row in rows] == [11]


def test_having_on_count_orders_runs_on_joins_shop(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    by_customer = find(candidates, "orders.customer_id", "count_orders")
    assert by_customer.is_aggregation
    filtered, rows = run_filtered(
        graph, connection, by_customer, "customers with more than 1 orders"
    )
    assert 'HAVING COUNT(DISTINCT "orders"."id") {op1} {value1}' in (
        filtered.sql_template
    )
    assert rows == [(1, 2)]


def test_date_after_january_2026_returns_later_orders(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders.id", "orders.customer_id", "orders.ordered_at")
    filtered, rows = run_filtered(
        graph, connection, orders, "orders after January 2026"
    )
    assert filtered.sentence.endswith("on ordered at after January 2026.")
    assert [row[0] for row in rows] == [11, 12]


def test_no_fitting_column_on_joins_shop_does_not_apply(
    graph: Graph, candidates: list[Candidate]
) -> None:
    orders = find(candidates, "orders.id", "orders.customer_id", "orders.ordered_at")
    question = "orders with total amount more than 100"
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    assert WhereOperator(graph).applies_to(orders, parameters) is False
