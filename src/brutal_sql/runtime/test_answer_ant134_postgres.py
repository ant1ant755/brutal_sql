"""ANT-134 end to end on joins_shop: the lowest total and "the most orders".

Every answer is compared with hand-written SQL that keeps the groups with no
rows (Lamp was never ordered, Bob placed no order), on the shared rows and
again with tie rows added in a transaction that is rolled back (TIES:
Carol gets a second order, holding 6 Notebooks, and Dan joins with none).
Never skipped: start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.operators.test_compare_grouped_postgres import TIES
from brutal_sql.runtime.test_answer_ant130_postgres import prepared_at
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
EXTREME = "WITH t AS ({groups}) SELECT k FROM t WHERE n = (SELECT {fn}(n) FROM t)"
CUSTOMER_ORDERS = f"""SELECT c.name AS k, COUNT(o.id) AS n FROM {S}.customer c
    LEFT JOIN {S}.orders o ON o.customer_id = c.id GROUP BY c.id, c.name"""
PRODUCT_QUANTITY = f"""SELECT p.title AS k, COALESCE(SUM(oi.quantity), 0) AS n
    FROM {S}.products p LEFT JOIN {S}.order_items oi ON oi.product_id = p.id
    GROUP BY p.id, p.title"""
ORDER_ITEMS = f"""SELECT o.id::text AS k, COUNT(oi.id) AS n FROM {S}.orders o
    LEFT JOIN {S}.order_items oi ON oi.order_id = o.id GROUP BY o.id"""


@pytest.fixture(scope="module", params=[(3, 1, 1, 1), (3, 2, 1, 1)], ids=str)
def prepared(
    request: pytest.FixtureRequest,
    joins_shop_schema: ConnectionSettings,
    tmp_path_factory: pytest.TempPathFactory,
) -> PreparedSchema:
    """joins_shop at the Ask page's default caps and at the tests' 3/2/1/1."""
    folder: Path = tmp_path_factory.mktemp("ant134")
    return prepared_at(joins_shop_schema, folder, request.param)


def first_columns(
    settings: ConnectionSettings, result: Answer, hand: str, extra: tuple[str, ...]
) -> tuple[list[str], list[str]]:
    """Return the answer's first column and the hand-written SQL's, both
    sorted as text, run after the extra statements in a rolled-back
    transaction."""
    assert result.chosen is not None
    query = result.chosen.query
    with open_connection(settings) as connection:
        for statement in extra:
            connection.exec_driver_sql(statement)
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
        expected = connection.exec_driver_sql(hand).fetchall()
        connection.rollback()
    return sorted(str(row[0]) for row in rows), sorted(str(row[0]) for row in expected)


@pytest.mark.parametrize(
    "question",
    [
        "the product with the lowest total quantity",
        "the product with the smallest total quantity",
        "products with the lowest total quantity",
        "the product with the lowest total quantities",
        "the product with the least total quantity",
        "product with the lowest total quantity ordered",
        "the product with the lowest sum of quantity",
        "the product with the smallest sum of the quantity",
        "the products with the least total quantities",
        "the product with the lowest quantity sold",
        "lowest quantity sold",
        "least quantity sold",
        "fewest quantity sold",
    ],
)
def test_the_lowest_total_is_refused_or_keeps_the_never_ordered_product(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    """main gave Notebook: the groups with no rows were left out."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        return
    hand = EXTREME.format(groups=PRODUCT_QUANTITY, fn="MIN")
    for extra in ((), tuple(TIES)):
        got, expected = first_columns(joins_shop_schema, result, hand, extra)
        assert got == expected, question
    assert expected == ["Lamp"]


@pytest.mark.parametrize(
    "question",
    [
        "the customer with the most orders",
        "customer with the most orders",
        "the customer who placed the most orders",
        "the customer with the highest number of orders",
    ],
)
def test_the_customer_with_the_most_orders_keeps_ties(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    hand = EXTREME.format(groups=CUSTOMER_ORDERS, fn="MAX")
    assert first_columns(joins_shop_schema, result, hand, ()) == (
        ["Alice"],
        ["Alice"],
    )
    tied = first_columns(joins_shop_schema, result, hand, tuple(TIES))
    assert tied == (["Alice", "Carol"], ["Alice", "Carol"]), question


def test_the_most_orders_shows_the_count_of_two(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    result = answer(prepared, "the customer with the most orders")
    assert result.chosen is not None
    with open_connection(joins_shop_schema) as connection:
        query = result.chosen.query
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    assert [tuple(row) for row in rows] == [("Alice", 2)]


def test_the_customer_with_the_fewest_orders_keeps_the_customer_with_none(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    result = answer(prepared, "the customer with the fewest orders")
    assert result.status == ANSWERED
    hand = EXTREME.format(groups=CUSTOMER_ORDERS, fn="MIN")
    assert first_columns(joins_shop_schema, result, hand, ()) == (["Bob"], ["Bob"])
    tied = first_columns(joins_shop_schema, result, hand, tuple(TIES))
    assert tied == (["Bob", "Dan"], ["Bob", "Dan"])


@pytest.mark.parametrize(
    "question",
    ["the order with the most order items", "the order with the fewest order items"],
)
def test_a_count_grouped_by_other_rows_is_refused_or_right(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    """ "the most" read as a count found "order items, number of order items,
    by ordered at": dates, not orders. It must not answer."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        return
    fn = "MAX" if "most" in question else "MIN"
    hand = EXTREME.format(groups=ORDER_ITEMS, fn=fn)
    got, expected = first_columns(joins_shop_schema, result, hand, ())
    assert got == expected, question


@pytest.mark.parametrize(
    ("question", "fn"),
    [
        ("the product with the highest total quantity", "MAX"),
        ("the product with the highest total quantity ordered", "MAX"),
    ],
)
def test_the_highest_total_is_still_answered(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    fn: str,
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    hand = EXTREME.format(groups=PRODUCT_QUANTITY, fn=fn)
    assert first_columns(joins_shop_schema, result, hand, ()) == (["Pen"], ["Pen"])
    tied = first_columns(joins_shop_schema, result, hand, tuple(TIES))
    assert tied == (["Notebook", "Pen"], ["Notebook", "Pen"])


ROW_EXTREME = """SELECT {table}.id::text FROM {schema}.{table} AS {table}
    WHERE {table}.{column} = (SELECT {fn}({column}) FROM {schema}.{table})"""
OWN_TOTALS = [
    ("the product with the lowest total unit price", "products", "unit_price", "MIN"),
    ("products with the lowest total unit price", "products", "unit_price", "MIN"),
    ("the order item with the lowest total quantity", "order_items", "quantity", "MIN"),
    (
        "the order item with the highest total quantity",
        "order_items",
        "quantity",
        "MAX",
    ),
]


@pytest.mark.parametrize(("question", "table", "column", "fn"), OWN_TOTALS)
def test_a_total_of_a_columns_own_rows_is_still_answered(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    table: str,
    column: str,
    fn: str,
) -> None:
    """One row per that table: SUM over its own groups is the column, so
    the row-level reading is the answer (main gives it too)."""
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    hand = ROW_EXTREME.format(schema=S, table=table, column=column, fn=fn)
    for extra in ((), tuple(TIES)):
        got, expected = first_columns(joins_shop_schema, result, hand, extra)
        assert got == expected, question


def test_a_refused_total_names_its_cause(prepared: PreparedSchema) -> None:
    result = answer(prepared, "the order with the lowest total quantity")
    assert result.status == CANNOT_ANSWER
    assert result.reason
