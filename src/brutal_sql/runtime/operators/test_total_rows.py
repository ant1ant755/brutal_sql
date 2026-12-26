"""Tests for total_rows (ANT-134): a lowest SUM over a LEFT JOIN, and a
row-level sort or compare the question asks a total of, on a hand-built graph."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, TableColumn
from brutal_sql.runtime.operators import CompareOverallOperator, OrderLimitOperator
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.test_compare_grouped import (
    CUSTOMER_FROM,
    GROUP,
    LEFT_ORDERS,
    extreme_parameters,
)
from brutal_sql.runtime.operators.test_order_limit import order_parameters
from brutal_sql.runtime.operators.test_ratio import (
    SUM,
    SUM_BY_COUNTRY,
    aggregation,
    shop_graph,
)
from brutal_sql.runtime.operators.total_rows import (
    asks_total_of,
    is_sum,
    lowest_total_fits,
)

GRAPH = shop_graph()
COMPARE = CompareOverallOperator(GRAPH)
ORDER = OrderLimitOperator(GRAPH)
LEFT_SUM = aggregation(
    f'SELECT "customer"."country", {SUM} AS "agg1"\n{CUSTOMER_FROM}\n'
    f"{LEFT_ORDERS}\n{GROUP}",
    ("customer.country", "agg1"),
    "customer, with orders placed if any, total of total amount, by country.",
)
ITEMS = Candidate(
    candidate_id="shop/v1/r:order_items",
    sentence="order items, with quantity.",
    sql_template='SELECT "order_items"."id", "order_items"."quantity"\n'
    'FROM "shop"."order_items" AS "order_items"',
    slots=(),
    tree_key="shop",
    shape_id="",
    output_columns=("order_items.id", "order_items.quantity"),
)
QUANTITY = OutputItem(
    "order_items.quantity",
    '"order_items"."quantity"',
    TableColumn("order_items", "quantity"),
    ColumnRole.MEASURE,
    "quantity",
)
AMOUNT = dataclasses.replace(
    QUANTITY,
    name="orders.total_amount",
    expression='"orders"."total_amount"',
    column=TableColumn("orders", "total_amount"),
    words="total amount",
)


def aggregate_of(candidate: Candidate) -> OutputItem:
    """Return the candidate's one aggregate output item."""
    (item,) = [item for item in output_items(GRAPH, candidate) if item.is_aggregate]
    return item


@pytest.mark.parametrize(
    "question",
    [
        "the order item with the lowest total quantity",
        "the product with the highest Total Quantity",
        "orders with the smallest sum of quantity",
        "the sum of the quantity per order",
        "the lowest total quantities",
    ],
)
def test_a_total_of_the_column_is_asked(question: str) -> None:
    assert asks_total_of(question, QUANTITY), question


@pytest.mark.parametrize(
    ("question", "item"),
    [
        ("the order item with the lowest quantity", QUANTITY),
        ("the total number of items and their quantity", QUANTITY),
        ("the order with the lowest total amount", AMOUNT),
        ("top 3 orders by total amount", AMOUNT),
        ("the total quantityish", QUANTITY),
        (None, QUANTITY),
    ],
)
def test_no_total_of_the_column_is_asked(
    question: str | None, item: OutputItem
) -> None:
    assert not asks_total_of(question, item), question


def test_an_aggregate_item_is_never_read_as_a_row_level_total() -> None:
    summed = aggregate_of(LEFT_SUM)
    assert not asks_total_of("the lowest total total amount", summed)
    assert not asks_total_of("the lowest total quantity", summed)


def test_is_sum_only_for_a_sum_aggregate() -> None:
    assert is_sum(aggregate_of(LEFT_SUM))
    maximum = dataclasses.replace(
        LEFT_SUM, sql_template=LEFT_SUM.sql_template.replace("SUM(", "MAX(")
    )
    assert not is_sum(aggregate_of(maximum))
    assert not is_sum(QUANTITY)


def test_a_sum_over_a_left_joined_table_does_not_fit_the_lowest() -> None:
    assert not lowest_total_fits(LEFT_SUM, aggregate_of(LEFT_SUM))


def test_a_sum_over_an_inner_tree_and_other_items_fit_the_lowest() -> None:
    assert lowest_total_fits(SUM_BY_COUNTRY, aggregate_of(SUM_BY_COUNTRY))
    maximum = dataclasses.replace(
        LEFT_SUM, sql_template=LEFT_SUM.sql_template.replace("SUM(", "MAX(")
    )
    assert lowest_total_fits(maximum, aggregate_of(maximum))
    assert lowest_total_fits(ITEMS, QUANTITY)


def test_compare_overall_min_of_a_left_joined_sum_is_refused_max_is_not() -> None:
    lowest = extreme_parameters("the country with the lowest total amount")
    highest = extreme_parameters("the country with the highest total amount")
    assert not COMPARE.applies_to(LEFT_SUM, lowest)
    assert COMPARE.applies_to(LEFT_SUM, highest)
    assert COMPARE.applies_to(SUM_BY_COUNTRY, lowest)


def test_order_limit_asc_of_a_left_joined_sum_is_refused_desc_is_not() -> None:
    lowest = order_parameters("the country with the lowest total amount")
    highest = order_parameters("the country with the highest total amount")
    assert not ORDER.applies_to(LEFT_SUM, lowest)
    assert ORDER.applies_to(LEFT_SUM, highest)
    assert ORDER.applies_to(SUM_BY_COUNTRY, lowest)


@pytest.mark.parametrize(
    "question",
    ["the order item with the lowest total quantity", "the highest total quantity"],
)
def test_a_row_level_sort_or_compare_is_refused_for_a_total(question: str) -> None:
    assert not ORDER.applies_to(ITEMS, order_parameters(question))
    assert not COMPARE.applies_to(ITEMS, extreme_parameters(question))


@pytest.mark.parametrize(
    "question",
    ["the order item with the lowest quantity", "the highest quantity"],
)
def test_a_row_level_sort_or_compare_still_applies_without_total(
    question: str,
) -> None:
    assert ORDER.applies_to(ITEMS, order_parameters(question))
    assert COMPARE.applies_to(ITEMS, extreme_parameters(question))
