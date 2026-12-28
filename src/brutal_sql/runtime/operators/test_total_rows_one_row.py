"""When a "total <column>" question keeps its row-level reading (ANT-134).

totals_one_row holds when the candidate is a plain join tree of the one
table the column belongs to and the question names that table first: each
row is its own group, so SUM(column) over it is the column. "the order
item with the lowest total quantity" is then one order item, while "the
order with the lowest total quantity" over the same candidate is not.
"""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.order_limit import fits_totals
from brutal_sql.runtime.operators.test_ratio import SUM_BY_COUNTRY
from brutal_sql.runtime.operators.test_total_rows import (
    GRAPH,
    ITEMS,
    LEFT_SUM,
    QUANTITY,
    SUM_BY_ITEM,
    aggregate_of,
)
from brutal_sql.runtime.operators.total_rows import (
    asks_total_of,
    first_table_named,
    misses_a_total,
    totals_one_row,
)

ORDER_ITEMS_TREE = Candidate(
    candidate_id="shop/v1/r:orders",
    sentence="orders, with order items if any, with quantity.",
    sql_template='SELECT "orders"."id", "order_items"."quantity"\n'
    'FROM "shop"."orders" AS "orders"\n'
    'LEFT JOIN "shop"."order_items" AS "order_items" '
    'ON "order_items"."order_id" = "orders"."id"',
    slots=(),
    tree_key="shop",
    shape_id="",
    output_columns=("orders.id", "order_items.quantity"),
)


def test_fits_totals_refuses_a_row_level_total_of_a_joined_table() -> None:
    """The tree repeats an order per item, so SUM(quantity) is not quantity."""
    question = "the order item with the lowest total quantity"
    assert not fits_totals(GRAPH, ORDER_ITEMS_TREE, QUANTITY, "ASC", question)
    assert not fits_totals(GRAPH, ORDER_ITEMS_TREE, QUANTITY, "DESC", question)
    summed = aggregate_of(LEFT_SUM)
    assert not fits_totals(GRAPH, LEFT_SUM, summed, "ASC", None)


def test_fits_totals_keeps_the_rest() -> None:
    assert fits_totals(GRAPH, ITEMS, QUANTITY, "ASC", "the lowest quantity")
    assert fits_totals(GRAPH, ITEMS, QUANTITY, "ASC", None)
    summed = aggregate_of(LEFT_SUM)
    assert fits_totals(GRAPH, LEFT_SUM, summed, "DESC", "the lowest total amount")
    by_country = aggregate_of(SUM_BY_COUNTRY)
    assert fits_totals(GRAPH, SUM_BY_COUNTRY, by_country, "ASC", None)
    question = "the order item with the lowest total quantity"
    assert fits_totals(GRAPH, ITEMS, QUANTITY, "ASC", question)


@pytest.mark.parametrize(
    "question",
    [
        "the order item with the lowest total quantity",
        "order items with the highest sum of quantity",
        "the order item with the lowest quantity sold",
    ],
)
def test_the_rows_of_the_columns_own_table_are_their_own_total(question: str) -> None:
    assert totals_one_row(GRAPH, ITEMS, QUANTITY, question), question
    assert not misses_a_total(GRAPH, ITEMS, QUANTITY, question), question


@pytest.mark.parametrize(
    ("candidate", "question"),
    [
        (ITEMS, "the order with the lowest total quantity"),
        (ITEMS, "the lowest total quantity"),
        (ITEMS, None),
        (ORDER_ITEMS_TREE, "the order item with the lowest total quantity"),
        (SUM_BY_ITEM, "the order item with the lowest total quantity"),
    ],
)
def test_rows_are_not_their_own_total(
    candidate: Candidate, question: str | None
) -> None:
    assert not totals_one_row(GRAPH, candidate, QUANTITY, question), question
    assert misses_a_total(GRAPH, candidate, QUANTITY, question) == (
        question is not None
    ), question


def test_quantity_sold_asks_for_a_total_of_the_quantity() -> None:
    assert asks_total_of("the order with the lowest quantity sold", QUANTITY)
    assert asks_total_of("fewest quantities sold", QUANTITY)
    assert not asks_total_of("the order with the lowest quantity", QUANTITY)
    assert not asks_total_of("products sold", QUANTITY)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("the order item with the lowest total quantity", "order_items"),
        ("the order with the lowest total quantity", "orders"),
        ("order items with the highest quantity", "order_items"),
        ("which customers placed the most orders", "customer"),
        ("the lowest total quantity", None),
        ("", None),
    ],
)
def test_first_table_named_is_the_first_table_the_question_names(
    question: str, expected: str | None
) -> None:
    """The longest name wins, so "order item" beats "order"."""
    assert first_table_named(GRAPH, question) == expected
