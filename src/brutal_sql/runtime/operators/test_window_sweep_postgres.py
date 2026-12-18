"""Every window on joins_shop at the default caps is right (ANT-103).

Never skipped: start the database with `docker compose up -d`. All
candidates of the default caps (5 tables, 2 attributes, 2 GROUP BY columns,
2 aggregates) are built; wherever the window operator applies, its window
value must equal a hand-written query, row by row when the row table's key
is in the output, else as (date, value) pairs. A refused candidate is fine;
a wrong answer is not. Each question must apply to at least one candidate,
its hand-written answer must hold a value that is not NULL (so an operator
giving NULL everywhere cannot pass), and a tree of three or more tables
must be checked row by row. A date gap is never filtered (the day-gap
filter is ANT-122): "more than 30 days ..." passes its value and must give
the plain gap; only a running total carries a filter here.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine

from brutal_sql.candidates import Candidate, build_candidates, fill_candidate
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.prepared_schema import DEFAULT_CAPS
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operators import WindowOperator, possessive_window_hint
from brutal_sql.runtime.operators.sql_clauses import joined_tables

pytestmark = pytest.mark.postgres

S = "joins_shop"
GAP_BY_CUSTOMER = f"""SELECT id, ordered_at, EXTRACT(EPOCH FROM ordered_at
    - LAG(ordered_at) OVER (PARTITION BY customer_id ORDER BY ordered_at, id))
    / 86400 AS v FROM {S}.orders"""
TOTAL_BY_CUSTOMER = f"""SELECT id, ordered_at, SUM(total_amount) OVER
    (PARTITION BY customer_id ORDER BY ordered_at, id) AS v FROM {S}.orders"""
ITEMS = f"FROM {S}.order_items i JOIN {S}.orders o ON o.id = i.order_id"
HAND_WRITTEN = {
    "orders with time since previous order per customer": ("orders", GAP_BY_CUSTOMER),
    "days between each order and the customer's previous order": (
        "orders",
        GAP_BY_CUSTOMER,
    ),
    "orders with more than 30 days since previous order per customer": (
        "orders",
        GAP_BY_CUSTOMER,
    ),
    "orders with running total of total amount per customer": (
        "orders",
        TOTAL_BY_CUSTOMER,
    ),
    "orders whose running total of total amount per customer is more than 10": (
        "orders",
        f"SELECT * FROM ({TOTAL_BY_CUSTOMER}) r WHERE v > 10",
    ),
    "orders with running total of order amount": (
        "orders",
        f"""SELECT id, ordered_at, SUM(total_amount) OVER (ORDER BY ordered_at,
        id) FROM {S}.orders""",
    ),
    "orders with change in total amount since previous order per customer": (
        "orders",
        f"""SELECT id, ordered_at, total_amount - LAG(total_amount) OVER
        (PARTITION BY customer_id ORDER BY ordered_at, id) FROM {S}.orders""",
    ),
    "order items with running total of quantity per order": (
        "order_items",
        f"""SELECT i.id, o.ordered_at, SUM(i.quantity) OVER (PARTITION BY
        i.order_id ORDER BY o.ordered_at, i.id) {ITEMS}""",
    ),
    "order items with running total of quantity per customer": (
        "order_items",
        f"""SELECT i.id, o.ordered_at, SUM(i.quantity) OVER (PARTITION BY
        o.customer_id ORDER BY o.ordered_at, i.id) {ITEMS}""",
    ),
    "order items with change in quantity since previous order item per order": (
        "order_items",
        f"""SELECT i.id, o.ordered_at, i.quantity - LAG(i.quantity) OVER
        (PARTITION BY i.order_id ORDER BY o.ordered_at, i.id) {ITEMS}""",
    ),
    "orders with time since previous order": (
        "orders",
        f"""SELECT id, ordered_at, EXTRACT(EPOCH FROM ordered_at - LAG(ordered_at)
        OVER (ORDER BY ordered_at, id)) / 86400 FROM {S}.orders""",
    ),
    "complaints with time since previous complaint": (
        "complaints",
        f"""SELECT id, created_at, EXTRACT(EPOCH FROM created_at - LAG(created_at)
        OVER (ORDER BY created_at, id)) / 86400 FROM {S}.complaints""",
    ),
}


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, *DEFAULT_CAPS[:4])


@pytest.fixture(scope="module")
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def window_parameters(question: str, graph: Graph) -> dict:
    """Return the question's window hint (possessive first) and filter value."""
    hint = possessive_window_hint(question) or next(
        h for h in read_hints(question) if h.operator == "window"
    )
    parameters: dict = {"hint": hint, "question": question}
    values = [v for v in extract_values(question, graph) if v.comparison]
    if values:
        parameters["value"] = values[0]
    return parameters


def number(value: object) -> object:
    """Return value rounded to 4 places if it is a number."""
    return round(float(value), 4) if isinstance(value, (Decimal, float)) else value


def windowed_rows(
    operator: WindowOperator, candidate: Candidate, parameters: dict, db: Connection
) -> list[tuple]:
    """Return the rows of the candidate with the window applied."""
    windowed, values = operator.apply_with_values(candidate, parameters)
    filled = fill_candidate(windowed, values=values)
    return db.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def check_candidate(
    operator: WindowOperator,
    candidate: Candidate,
    parameters: dict,
    db: Connection,
    expected: list[tuple],
) -> None:
    """Assert one candidate's window values, per row when its key is shown."""
    choice = operator.choose(candidate, parameters)
    rows = windowed_rows(operator, candidate, parameters, db)
    key = f"{choice.row_table}.id"
    if key in candidate.output_columns:
        at = candidate.output_columns.index(key)
        got = sorted((row[at], number(row[-1])) for row in rows)
        assert got == sorted((row[0], number(row[2])) for row in expected)
        return
    at = candidate.output_columns.index(choice.order.name)
    got = sorted(((row[at], number(row[-1])) for row in rows), key=str)
    assert got == sorted(((row[1], number(row[2])) for row in expected), key=str)


@pytest.mark.parametrize("question", sorted(HAND_WRITTEN))
def test_every_window_at_the_default_caps_equals_the_hand_written_query(
    graph: Graph,
    candidates: list[Candidate],
    connection: Connection,
    question: str,
) -> None:
    table, sql = HAND_WRITTEN[question]
    expected = connection.exec_driver_sql(sql).fetchall()
    assert any(row[-1] is not None for row in expected), "no value to check"
    operator, parameters = WindowOperator(graph), window_parameters(question, graph)
    applied = [c for c in candidates if operator.applies_to(c, parameters)]
    assert applied, f"no candidate took {question!r}"
    for candidate in applied:
        assert operator.choose(candidate, parameters).row_table == table
        check_candidate(operator, candidate, parameters, connection, expected)


def test_the_sweep_checks_three_table_trees_row_by_row(
    graph: Graph, candidates: list[Candidate]
) -> None:
    question = "order items with running total of quantity per customer"
    operator, parameters = WindowOperator(graph), window_parameters(question, graph)
    big = [
        c
        for c in candidates
        if len(joined_tables(c.sql_template)) >= 3
        and "order_items.id" in c.output_columns
        and operator.applies_to(c, parameters)
    ]
    assert big, "no tree of three or more tables was checked row by row"
