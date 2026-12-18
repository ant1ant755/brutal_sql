"""Every compare_group form 1 on joins_shop at the default caps is right (ANT-120).

Never skipped: start the database with `docker compose up -d`. All
candidates of the default caps (5 tables, 2 attributes, 2 GROUP BY columns,
2 aggregates) are built; wherever form 1 (a measure against its group's
average) applies, its rows must equal a hand-written query, row by row when
the measure table's key is in the output, else as (measure, average) pairs.
A refused candidate is fine; a wrong answer is not. Each question must
apply to at least one candidate and its hand-written answer must hold a
row, and trees of three or more tables must be checked row by row.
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
from brutal_sql.runtime.operators import CompareGroupOperator
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.test_compare_group import compare_group_parameters

pytestmark = pytest.mark.postgres

SCHEMA = "joins_shop"
ORDERS = f"FROM {SCHEMA}.orders o JOIN {SCHEMA}.customer c ON c.id = o.customer_id"
ITEMS = f"FROM {SCHEMA}.order_items i JOIN {SCHEMA}.orders o ON o.id = i.order_id"
ITEMS_COUNTRY = f"{ITEMS} JOIN {SCHEMA}.customer c ON c.id = o.customer_id"
ITEMS_PRODUCT = (
    f"FROM {SCHEMA}.order_items i JOIN {SCHEMA}.products p ON p.id = i.product_id"
)
ORDER_TOTAL = "o.id, o.total_amount, AVG(o.total_amount) OVER (PARTITION BY {})"
ITEM_QUANTITY = "i.id, i.quantity, AVG(i.quantity) OVER (PARTITION BY {})"
HAND_WRITTEN = {
    "orders with total amount above average per customer": (
        "orders",
        ">",
        f"SELECT {ORDER_TOTAL.format('o.customer_id')} {ORDERS}",
    ),
    "orders with total amount below average per customer": (
        "orders",
        "<",
        f"SELECT {ORDER_TOTAL.format('o.customer_id')} {ORDERS}",
    ),
    "orders with total amount above average per country": (
        "orders",
        ">",
        f"SELECT {ORDER_TOTAL.format('c.country')} {ORDERS}",
    ),
    "order items with quantity above average per order": (
        "order_items",
        ">",
        f"SELECT {ITEM_QUANTITY.format('i.order_id')} {ITEMS}",
    ),
    "order items with quantity above average per customer": (
        "order_items",
        ">",
        f"SELECT {ITEM_QUANTITY.format('o.customer_id')} {ITEMS}",
    ),
    "order items with quantity above average per country": (
        "order_items",
        ">",
        f"SELECT {ITEM_QUANTITY.format('c.country')} {ITEMS_COUNTRY}",
    ),
    "order items with quantity below average per product": (
        "order_items",
        "<",
        f"SELECT {ITEM_QUANTITY.format('i.product_id')} {ITEMS}",
    ),
    "order items with quantity above average per category": (
        "order_items",
        ">",
        f"SELECT {ITEM_QUANTITY.format('p.category')} {ITEMS_PRODUCT}",
    ),
    "products with unit price above average per category": (
        "products",
        ">",
        f"""SELECT id, unit_price, AVG(unit_price) OVER (PARTITION BY category)
        FROM {SCHEMA}.products""",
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


def number(value: object) -> object:
    """Return value rounded to 4 places if it is a number."""
    return round(float(value), 4) if isinstance(value, (Decimal, float)) else value


def expected_rows(db: Connection, question: str) -> list[tuple]:
    """Return the hand-written (key, measure, average) rows the question keeps."""
    _, comparison, sql = HAND_WRITTEN[question]
    kept = f"SELECT * FROM ({sql}) r(k, m, a) WHERE m {comparison} a"
    rows = db.exec_driver_sql(kept).fetchall()
    return [tuple(number(value) for value in row) for row in rows]


def compared_rows(
    operator: CompareGroupOperator,
    candidate: Candidate,
    parameters: dict,
    db: Connection,
) -> list[tuple]:
    """Return the rows of the candidate with form 1 applied."""
    compared, values = operator.apply_with_values(candidate, parameters)
    filled = fill_candidate(compared, values=values)
    return db.exec_driver_sql(filled.sql, filled.parameters).fetchall()


def check_candidate(
    operator: CompareGroupOperator,
    candidate: Candidate,
    parameters: dict,
    db: Connection,
    expected: list[tuple],
) -> None:
    """Assert one candidate's kept rows, per row when its key is shown."""
    chosen = operator.choose(candidate, parameters)
    rows = compared_rows(operator, candidate, parameters, db)
    at = candidate.output_columns.index(chosen.item.name)
    key = f"{chosen.item.column.table}.id"
    if key in candidate.output_columns:
        key_at = candidate.output_columns.index(key)
        got = sorted((row[key_at], number(row[at]), number(row[-1])) for row in rows)
        assert got == sorted(expected), candidate.candidate_id
        return
    got = sorted((number(row[at]), number(row[-1])) for row in rows)
    assert got == sorted(row[1:] for row in expected), candidate.candidate_id


def applied_candidates(
    graph: Graph, candidates: list[Candidate], question: str
) -> tuple[CompareGroupOperator, dict, list[Candidate]]:
    """Return the operator, the question's parameters and the candidates
    form 1 applies to."""
    operator = CompareGroupOperator(graph)
    parameters = compare_group_parameters(question)
    applied = [
        candidate
        for candidate in candidates
        if operator.applies_to(candidate, parameters)
    ]
    return operator, parameters, applied


@pytest.mark.parametrize("question", sorted(HAND_WRITTEN))
def test_every_group_average_at_the_default_caps_equals_the_hand_written_query(
    graph: Graph,
    candidates: list[Candidate],
    connection: Connection,
    question: str,
) -> None:
    expected = expected_rows(connection, question)
    assert expected, "no row to check"
    operator, parameters, applied = applied_candidates(graph, candidates, question)
    assert applied, f"no candidate took {question!r}"
    for candidate in applied:
        chosen = operator.choose(candidate, parameters)
        assert chosen.item.column.table == HAND_WRITTEN[question][0]
        check_candidate(operator, candidate, parameters, connection, expected)


@pytest.mark.parametrize(
    "question",
    [
        "order items with quantity above average per country",
        "order items with quantity above average per customer",
    ],
)
def test_the_sweep_checks_three_table_trees_row_by_row(
    graph: Graph, candidates: list[Candidate], question: str
) -> None:
    _, _, applied = applied_candidates(graph, candidates, question)
    big = [
        candidate
        for candidate in applied
        if len(joined_tables(candidate.sql_template)) >= 3
        and "order_items.id" in candidate.output_columns
    ]
    assert big, f"no tree of three or more tables was checked for {question!r}"


def test_fan_out_trees_are_refused_at_the_default_caps(
    graph: Graph, candidates: list[Candidate]
) -> None:
    """A regression guard only: the graph-only check of main already refused
    orders joined to their items. The fix itself is proven by the shapes in
    test_compare_group_fan_out.py, which main accepted."""
    question = "orders with total amount above average per customer"
    _, _, applied = applied_candidates(graph, candidates, question)
    repeating = [
        candidate.candidate_id
        for candidate in candidates
        if "orders.total_amount" in candidate.output_columns
        and "order_items" in joined_tables(candidate.sql_template)
    ]
    assert repeating, "no tree joining orders to its items was built"
    assert not {candidate.candidate_id for candidate in applied} & set(repeating)
