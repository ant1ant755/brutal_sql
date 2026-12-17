"""Definition of done for ANT-100: compare with an overall value on joins_shop.

Never skipped: start the database with `docker compose up -d`. The orders
have total amounts 7.00 (10), 7.50 (11) and 0.00 (12), so the average is
about 4.83: orders 10 and 11 are above it and order 12 below. Order 10 has
two items, so an average over orders joined to their items would be about
7.17 and keep order 11 only.

The PR #101 review cases: order 12 (the lowest) has no items, so an inner
join to order_items drops it; a filter "total amount less than 7.2" drops
order 11 (the highest).
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operators import (
    CompareOverallOperator,
    OrderLimitOperator,
    WhereOperator,
    extreme_hint,
)
from brutal_sql.runtime.operators.compare_overall import is_plain_measure
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_compare_overall import compare_parameters
from brutal_sql.runtime.operators.test_order_limit import order_parameters
from brutal_sql.runtime.operators.test_order_limit_postgres import find
from brutal_sql.runtime.operators.test_where import where_parameters

pytestmark = pytest.mark.postgres

ORDER_COLUMNS = ("orders.id", "orders.customer_id", "orders.total_amount")
ITEM_ORDERS = "order_items+orders[order_items_order_id_fkey:inner:]"
ITEM_COLUMNS = ("order_items.id", "order_items.order_id", "order_items.product_id")
HAND_WRITTEN = """SELECT o.id, o.customer_id, o.total_amount
FROM joins_shop.orders AS o
WHERE o.total_amount > (SELECT AVG(total_amount) FROM joins_shop.orders)"""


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


def run_compared(
    graph: Graph, candidate: Candidate, parameters: dict, connection: Connection
) -> list[tuple]:
    """Apply the operator, fill the candidate and return its rows."""
    compared, values = CompareOverallOperator(graph).apply_with_values(
        candidate, parameters
    )
    filled = fill_candidate(compared, values=values)
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def test_orders_above_average_amount_matches_hand_written_query(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    parameters = compare_parameters("orders above the average amount")
    rows = run_compared(graph, orders, parameters, connection)
    expected = connection.exec_driver_sql(HAND_WRITTEN).fetchall()
    assert sorted(rows) == sorted(expected)
    assert sorted(row[0] for row in rows) == [10, 11]


def test_below_average_keeps_the_orders_under_it(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    parameters = compare_parameters("orders with total amount below average")
    rows = run_compared(graph, orders, parameters, connection)
    assert [row[0] for row in rows] == [12]


def test_average_reads_the_column_table_only(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    joined = find(candidates, ITEM_ORDERS, ITEM_COLUMNS + ORDER_COLUMNS)
    parameters = compare_parameters("orders above the average amount")
    rows = run_compared(graph, joined, parameters, connection)
    order_id = joined.output_columns.index("orders.id")
    assert sorted({row[order_id] for row in rows}) == [10, 11]


def test_the_highest_total_amount_keeps_the_top_order(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    question = "orders with the highest total amount"
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    parameters = {"hint": extreme_hint(order), "question": question}
    rows = run_compared(graph, orders, parameters, connection)
    assert [row[0] for row in rows] == [11]


def shows_a_measure(graph: Graph, candidate: Candidate) -> bool:
    """Return True if the candidate's output has a plain measure column."""
    return any(is_plain_measure(item) for item in output_items(graph, candidate))


def test_applies_only_to_plain_candidates_showing_a_measure(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = CompareOverallOperator(graph)
    parameters = compare_parameters("orders above the average amount")
    applied = [c for c in candidates if operator.applies_to(c, parameters)]
    assert applied, "the operator applied to no candidate"
    assert all(shows_a_measure(graph, c) for c in applied)
    assert not any(c.is_aggregation for c in applied)
    without = [c for c in candidates if not shows_a_measure(graph, c)]
    assert without and not any(operator.applies_to(c, parameters) for c in without)


ABOVE = "orders above the average amount"
FILTERED_HIGHEST = (
    "orders with total amount less than 7.2 with the highest total amount"
)


def extreme_parameters(question: str) -> dict[str, object]:
    """Return the MAX / MIN compare_overall parameters of the question."""
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    return {"hint": extreme_hint(order), "question": question}


def rows_of(connection: Connection, candidate: Candidate, values: dict) -> list:
    """Fill the candidate with values and return its rows."""
    filled = fill_candidate(candidate, values=values)
    return connection.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def test_average_amount_compares_total_amount_only(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = CompareOverallOperator(graph)
    parameters = compare_parameters(ABOVE)
    compared = [
        operator.apply(c, parameters).sql_template.rsplit("\n", 1)[-1]
        for c in candidates
        if operator.applies_to(c, parameters)
    ]
    assert compared, "no candidate compared total_amount"
    assert all('"orders"."total_amount" > (SELECT AVG(' in sql for sql in compared)
    assert not any("quantity" in sql or "price" in sql for sql in compared)


def test_average_amount_does_not_reach_quantity_or_unit_price(
    graph: Graph, candidates: list[Candidate]
) -> None:
    operator = CompareOverallOperator(graph)
    parameters = compare_parameters(ABOVE)
    for tree_key in ("order_items[]", "products[]"):
        plain = [c for c in candidates if c.tree_key == tree_key]
        assert plain and not any(operator.applies_to(c, parameters) for c in plain)
    joined = find(candidates, ITEM_ORDERS, ITEM_COLUMNS + ORDER_COLUMNS)
    assert operator.applies_to(joined, parameters)


def compared_columns(
    graph: Graph, candidates: list[Candidate], question: str
) -> list[str]:
    """Return the WHERE line the operator adds, for each candidate it applies to."""
    operator = CompareOverallOperator(graph)
    parameters = compare_parameters(question)
    return [
        operator.apply(c, parameters).sql_template.rsplit("\n", 1)[-1]
        for c in candidates
        if operator.applies_to(c, parameters)
    ]


@pytest.mark.parametrize(
    ("question", "unrelated"),
    [
        ("order items above the average amount", "quantity"),
        ("products above the average amount", "unit_price"),
    ],
)
def test_naming_the_table_does_not_compare_an_unrelated_measure(
    graph: Graph, candidates: list[Candidate], question: str, unrelated: str
) -> None:
    compared = compared_columns(graph, candidates, question)
    assert not any(unrelated in line for line in compared), question


def test_orders_above_the_average_amount_compares_total_amount(
    graph: Graph, candidates: list[Candidate]
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    compared = CompareOverallOperator(graph).apply(orders, compare_parameters(ABOVE))
    assert compared.sql_template.endswith(
        '"orders"."total_amount" > (SELECT AVG("overall"."total_amount") '
        'FROM "joins_shop"."orders" AS "overall")'
    )
    lines = compared_columns(graph, candidates, ABOVE)
    assert lines and all('"total_amount" > (SELECT AVG(' in line for line in lines)


def test_the_lowest_does_not_apply_where_the_join_drops_the_lowest_row(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    operator = CompareOverallOperator(graph)
    parameters = extreme_parameters("the order with the lowest total amount")
    joined = find(candidates, ITEM_ORDERS, ITEM_COLUMNS + ORDER_COLUMNS)
    assert not operator.applies_to(joined, parameters)
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    rows = rows_of(connection, operator.apply(orders, parameters), {})
    assert [row[0] for row in rows] == [12]


def test_the_highest_does_not_apply_after_a_filter(
    graph: Graph, candidates: list[Candidate], connection: Connection
) -> None:
    orders = find(candidates, "orders[]", ORDER_COLUMNS)
    where = where_parameters(FILTERED_HIGHEST, graph)
    filtered, values = WhereOperator(graph).apply_with_values(orders, where)
    operator = CompareOverallOperator(graph)
    assert not operator.applies_to(filtered, extreme_parameters(FILTERED_HIGHEST))
    ordered = OrderLimitOperator(graph).apply(
        filtered, order_parameters(FILTERED_HIGHEST)
    )
    assert [row[0] for row in rows_of(connection, ordered, values)] == [10]
