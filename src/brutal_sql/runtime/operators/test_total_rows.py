"""Tests for total_rows (ANT-134): a lowest SUM over a LEFT JOIN, and a
row-level sort or compare the question asks a total of, on a hand-built
graph. A candidate whose rows are already one per the column's own table
keeps its row-level reading (totals_one_row)."""

import dataclasses
import re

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
    groups_by_a_key,
    is_sum,
    lowest_total_fits,
    words_pattern,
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
    assert not lowest_total_fits(GRAPH, LEFT_SUM, aggregate_of(LEFT_SUM))


def test_a_sum_over_an_inner_tree_and_other_items_fit_the_lowest() -> None:
    assert lowest_total_fits(GRAPH, SUM_BY_COUNTRY, aggregate_of(SUM_BY_COUNTRY))
    maximum = dataclasses.replace(
        LEFT_SUM, sql_template=LEFT_SUM.sql_template.replace("SUM(", "MAX(")
    )
    assert lowest_total_fits(GRAPH, maximum, aggregate_of(maximum))
    assert lowest_total_fits(GRAPH, ITEMS, QUANTITY)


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
    [
        "the order with the lowest total quantity",
        "the customer with the highest Total Quantity",
        "the highest total quantity",
        "the order with the lowest quantity sold",
    ],
)
def test_a_row_level_sort_or_compare_is_refused_for_a_total(question: str) -> None:
    assert not ORDER.applies_to(ITEMS, order_parameters(question))
    assert not COMPARE.applies_to(ITEMS, extreme_parameters(question))


@pytest.mark.parametrize(
    "question",
    [
        "the order item with the lowest quantity",
        "the highest quantity",
        "the order item with the lowest total quantity",
        "order items with the highest total quantity",
    ],
)
def test_a_row_level_sort_or_compare_still_applies_without_total(
    question: str,
) -> None:
    assert ORDER.applies_to(ITEMS, order_parameters(question))
    assert COMPARE.applies_to(ITEMS, extreme_parameters(question))


ITEMS_FROM = 'FROM "shop"."order_items" AS "order_items"'
SUM_BY_ORDER = aggregation(
    'SELECT "order_items"."order_id", SUM("order_items"."quantity") AS "agg1"\n'
    f'{ITEMS_FROM}\nGROUP BY "order_items"."order_id"',
    ("order_items.order_id", "agg1"),
    "order items, total of quantity, by order id.",
)
SUM_BY_ITEM = aggregation(
    'SELECT "order_items"."id", SUM("order_items"."quantity") AS "agg1"\n'
    f'{ITEMS_FROM}\nGROUP BY "order_items"."id"',
    ("order_items.id", "agg1"),
    "order items, total of quantity, by id.",
)


def test_a_sum_grouped_by_a_foreign_key_does_not_fit_the_lowest() -> None:
    """An order with no item has no group at all: MIN never sees it."""
    assert not lowest_total_fits(GRAPH, SUM_BY_ORDER, aggregate_of(SUM_BY_ORDER))
    lowest = order_parameters("the order with the lowest total quantity")
    least = extreme_parameters("the order with the least total quantity")
    assert not ORDER.applies_to(SUM_BY_ORDER, lowest)
    assert not COMPARE.applies_to(SUM_BY_ORDER, least)


def test_a_sum_grouped_by_a_foreign_key_still_fits_the_highest() -> None:
    highest = order_parameters("the order with the highest total quantity")
    assert ORDER.applies_to(SUM_BY_ORDER, highest)
    assert COMPARE.applies_to(SUM_BY_ORDER, extreme_parameters(highest["question"]))


def test_a_sum_grouped_by_a_plain_column_fits_the_lowest() -> None:
    assert lowest_total_fits(GRAPH, SUM_BY_ITEM, aggregate_of(SUM_BY_ITEM))


@pytest.mark.parametrize(
    ("group", "expected"),
    [
        ('"order_items"."order_id"', True),
        ('"orders"."customer_id"', True),
        ('"order_items"."id"', False),
        ('"customer"."country"', False),
        ('"nowhere"."order_id"', False),
        ('DATE_TRUNC(\'day\', "orders"."id")', False),
    ],
)
def test_groups_by_a_key(group: str, expected: bool) -> None:
    assert groups_by_a_key(GRAPH, [group]) is expected


def test_one_column_of_a_composite_key_does_not_group_by_it() -> None:
    """Rows grouped by one column of a two-column key are no referenced row."""
    graph = shop_graph()
    graph.add_composite_foreign_key(
        "customer", ["country", "id"], "orders", ["id", "customer_id"], "g", "h"
    )
    one = ['"customer"."country"']
    assert not groups_by_a_key(graph, one)
    assert groups_by_a_key(graph, [*one, '"customer"."id"'])


def test_a_key_that_is_the_tables_own_primary_key_is_not_other_rows() -> None:
    """complaints.id -> orders.id groups complaints by its own rows, one each."""
    graph = shop_graph()
    graph.add_foreign_key("complaints", "id", "orders", "id", "i", "j")
    assert not groups_by_a_key(graph, ['"complaints"."id"'])


@pytest.mark.parametrize(
    ("words", "matches", "misses"),
    [
        ("quantity", ["quantity", "quantities", "Quantity"], ["quantit", "qty"]),
        ("total amount", ["total amount", "total  amounts"], ["total", "amount"]),
    ],
)
def test_words_pattern_takes_the_last_word_singular_or_plural(
    words: str, matches: list[str], misses: list[str]
) -> None:
    pattern = words_pattern(words)
    assert all(re.fullmatch(pattern, text, re.IGNORECASE) for text in matches)
    assert not any(re.fullmatch(pattern, text, re.IGNORECASE) for text in misses)
