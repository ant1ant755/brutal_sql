"""ANT-127: "order 10" filters no unnamed measure (where_guards), and
"top 3 customers by number of orders" ranks no count whose group the
question does not name (order_columns.names_its_group)."""

import pytest

from brutal_sql.graph import ColumnRole
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operators.order_columns import (
    choose_sort_item,
    names_its_group,
)
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_where import COUNT_BY_CUSTOMER, FULL_ORDERS
from brutal_sql.runtime.operators.test_where_guards import (
    ORDERS_PER_DAY,
    applies,
    tree_graph,
)
from brutal_sql.runtime.operators.where_guards import is_bare_amount


def measure_and_value(question: str) -> tuple:
    """Return total_amount of FULL_ORDERS and the question's first value."""
    graph = tree_graph()
    items = output_items(graph, FULL_ORDERS)
    item = next(item for item in items if item.role is ColumnRole.MEASURE)
    return item, extract_values(question, graph)[0]


@pytest.mark.parametrize("question", ["order 10", "orders 11", "show order 3"])
def test_a_bare_number_on_an_unnamed_measure_is_not_filtered(question: str) -> None:
    item, value = measure_and_value(question)
    assert is_bare_amount(question, item, value)
    assert not applies(FULL_ORDERS, question)


@pytest.mark.parametrize(
    "question",
    [
        "$7 orders",
        "7.50 orders",
        "orders with total amount 7",
        "orders with total amount more than 7",
        "orders over 7",
        "orders worth 7",
        "orders totalling 7",
        "orders costing 7",
        "orders valued at 7",
    ],
)
def test_money_a_named_column_or_a_comparison_is_filtered(question: str) -> None:
    assert applies(FULL_ORDERS, question)


def test_a_number_after_a_measure_verb_is_no_bare_amount() -> None:
    for question in ("orders worth 7", "orders costing 7", "products priced 4"):
        item, value = measure_and_value(question)
        assert not is_bare_amount(question, item, value), question


def test_is_bare_amount_needs_a_plain_number() -> None:
    item, value = measure_and_value("orders with total amount more than 7")
    assert not is_bare_amount("orders with total amount more than 7", item, value)
    item, money = measure_and_value("$7 orders")
    assert not is_bare_amount("$7 orders", item, money)
    item, date = measure_and_value("orders in January 2026")
    assert not is_bare_amount("orders in January 2026", item, date)


def sort_item(question: str, candidate) -> object:
    """Return choose_sort_item for the question's order_limit hint."""
    hint = next(hint for hint in read_hints(question) if hint.operator == "order_limit")
    return choose_sort_item(tree_graph(), candidate, hint.words, question)


def test_a_count_whose_group_is_not_named_is_not_ranked() -> None:
    question = "top 3 customers by number of orders"
    assert sort_item(question, ORDERS_PER_DAY) is None
    chosen = sort_item(question, COUNT_BY_CUSTOMER)
    assert chosen is not None and chosen.name == "count_orders"


def test_names_its_group_reads_the_group_or_its_table() -> None:
    items = output_items(tree_graph(), ORDERS_PER_DAY)
    count = next(item for item in items if item.is_aggregate)
    assert not names_its_group("top 3 customers by number of orders", count, items)
    assert names_its_group("days by number of orders ordered at", count, items)
    assert names_its_group(None, count, items)
    assert names_its_group("anything", None, items)
    plain = next(item for item in items if not item.is_aggregate)
    assert names_its_group("top 3 customers", plain, items)
