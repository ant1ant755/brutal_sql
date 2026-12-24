"""ANT-123: counted nouns with a filler word, or after "<group> with"."""

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph, TableColumn
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    shop_graph,
    where_parameters,
)
from brutal_sql.runtime.operators.test_where_binding import OPEN
from brutal_sql.runtime.operators.test_where_counted_nouns import (
    applies,
    counted_graph,
)
from brutal_sql.runtime.operators.where_columns import (
    attribute_distance,
    is_count_item,
    measure_named_after,
    twin_columns,
    value_span,
)
from brutal_sql.runtime.operators.where_nouns import (
    FAR,
    counted_noun_distance,
    counts_a_table,
    group_frame_gap,
    group_word,
    is_money,
    name_pattern,
)

COUNT_ORDERS = TableColumn("orders_by_customer", "count_orders")
ITEM_ONE = (
    "customers with more than 1 total orders",
    "customers with more than 1 placed orders",
    "customers with orders more than 1",
    "customers whose orders are more than 1",
)
"""The ticket's item 1: each bound the orders count slot before ANT-118."""


def span_of(question: str) -> MatchedWords:
    """Return the widened words of the question's first value."""
    return value_span(where_parameters(question, counted_graph())["value"])


def test_the_item_1_phrasings_bind_the_orders_count_slot_again() -> None:
    for question in ITEM_ONE:
        assert applies(OPEN, question), question


def test_the_item_1_phrasings_add_no_total_amount_filter() -> None:
    for question in ITEM_ONE:
        assert not applies(FULL_ORDERS, question), question


@pytest.mark.parametrize(
    "question",
    [
        "customers with more than 3 big orders",
        "customers with more than 1 total and orders",
        "customers with more than 1 totally orders",
        "customers with more than 1 placed big orders",
        "orders more than 3",
        "customers orders more than 3",
        "customers with orders that are more than 1",
        "customers with orders of more than 1",
        "products with orders more than 1",
        "customers with big orders more than 1",
    ],
)
def test_near_miss_phrasings_do_not_bind_the_orders_count_slot(question: str) -> None:
    assert not applies(OPEN, question), question


def test_a_named_measure_keeps_its_filter_next_to_the_new_forms() -> None:
    for question in (
        "total amount of orders over 100",
        "orders with total amount more than 100",
        "customers with total amount more than 100 of orders",
    ):
        assert applies(FULL_ORDERS, question), question


def test_counted_noun_distance_allows_one_filler_word() -> None:
    question = "customers with more than 1 total orders"
    assert counted_noun_distance(question, "count_orders", span_of(question)) == 7
    placed = "customers with more than 1 placed orders"
    assert counted_noun_distance(placed, "count_orders", span_of(placed)) == 8


def test_counted_noun_distance_refuses_other_words_between() -> None:
    for question in (
        "customers with more than 1 big orders",
        "customers with more than 1 total placed orders",
    ):
        words = span_of(question)
        assert counted_noun_distance(question, "count_orders", words) == FAR


def test_group_word_comes_from_the_key() -> None:
    graph = counted_graph()
    assert group_word(graph, "orders_by_customer") == "customer"
    assert group_word(graph, "order_items_by_order") == "order"


def test_group_word_is_none_without_a_node_or_a_key() -> None:
    graph = counted_graph()
    assert group_word(graph, "no_such_table") is None
    keyless = EntityNode(
        "totals", [EntityAttribute("count_x", "count_x", ColumnRole.MEASURE)]
    )
    assert group_word(Graph("shop", [keyless]), "totals") is None


def test_group_frame_gap_measures_from_the_noun_to_the_value() -> None:
    graph = counted_graph()
    with_orders = "customers with orders more than 1"
    assert group_frame_gap(with_orders, graph, COUNT_ORDERS, span_of(with_orders)) == 1
    whose = "customers whose orders are more than 1"
    assert group_frame_gap(whose, graph, COUNT_ORDERS, span_of(whose)) == 5


def test_group_frame_gap_is_far_without_the_frame_or_a_graph() -> None:
    graph = counted_graph()
    for question in (
        "orders more than 1",
        "total amount of orders over 100",
        "customers with orders, more than 1",
    ):
        assert group_frame_gap(question, graph, COUNT_ORDERS, span_of(question)) == FAR
    question = "customers with orders more than 1"
    assert group_frame_gap(question, None, COUNT_ORDERS, span_of(question)) == FAR
    amount = TableColumn("orders", "total_amount")
    assert group_frame_gap(question, graph, amount, span_of(question)) == FAR


def test_attribute_distance_reads_every_form() -> None:
    graph = counted_graph()
    after = "customers with more than 1 orders"
    assert attribute_distance(after, graph, COUNT_ORDERS, span_of(after)) == 1
    before = "customers with orders more than 1"
    assert attribute_distance(before, graph, COUNT_ORDERS, span_of(before)) == 1
    named = "customers with number of orders more than 1"
    assert attribute_distance(named, graph, COUNT_ORDERS, span_of(named)) == 1
    neither = "orders more than 1"
    assert attribute_distance(neither, graph, COUNT_ORDERS, span_of(neither)) == FAR


def test_name_pattern_matches_whole_words_only() -> None:
    pattern = name_pattern("order items")
    assert pattern.search("Order  Items of orders")
    assert pattern.search("order_items")
    assert not pattern.search("reorder items")
    assert not pattern.search("order itemsx")


def test_attribute_distance_of_a_column_not_in_the_graph_is_far() -> None:
    question = "customers with more than 1 orders"
    missing = TableColumn("no_such_table", "count_orders")
    assert (
        attribute_distance(question, counted_graph(), missing, span_of(question)) == FAR
    )


@pytest.mark.parametrize(
    "question",
    [
        "customers whose orders are over $100",
        "customers with orders over $100",
        "customers with more than $100 orders",
        "customers with orders more than 1.5",
        "customers with orders over 100 total amount",
        "customers with orders over 100 in total amount",
    ],
)
def test_money_or_a_measure_as_near_never_binds_a_count(question: str) -> None:
    assert not applies(OPEN, question), question


def test_is_money_reads_a_currency_sign_or_a_decimal() -> None:
    graph = counted_graph()
    for question in ("over $100", "over € 100", "over 7.50"):
        value = where_parameters(question, graph)["value"]
        assert is_money(question, value), question
    for question in ("over 100", "more than 1 orders"):
        value = where_parameters(question, graph)["value"]
        assert not is_money(question, value), question
        assert not is_money(None, value)


def test_counts_a_table_reads_a_table_right_after_the_value() -> None:
    graph = shop_graph()
    for question in (
        "customers with more than 1 total orders",
        "customers with more than 1 orders",
        "more than 1 order",
        "more than 2 placed customers",
    ):
        assert counts_a_table(question, graph, span_of(question)), question
    for question in (
        "total amount over 100 for orders",
        "customers with more than 3 big orders",
        "orders with total amount more than 100",
        "orders with more than 1 ordersx",
    ):
        assert not counts_a_table(question, graph, span_of(question)), question


def test_a_counted_table_refuses_a_plain_measure() -> None:
    graph = shop_graph()
    for question in (
        "customers with more than 1 total orders",
        "customers with more than 1 placed orders",
    ):
        parameters = where_parameters(question, graph)
        assert not WhereOperator(graph).applies_to(FULL_ORDERS, parameters), question
    named = where_parameters("orders with total amount more than 100", graph)
    assert WhereOperator(graph).applies_to(FULL_ORDERS, named)


def test_is_count_item_and_twin_columns() -> None:
    graph = counted_graph()
    items = output_items(graph, FULL_ORDERS)
    assert not any(is_count_item(item) for item in items)
    assert is_count_item(output_items(graph, COUNT_BY_CUSTOMER)[-1])
    assert twin_columns(None, COUNT_ORDERS) == {COUNT_ORDERS}
    assert twin_columns(graph, COUNT_ORDERS) == {COUNT_ORDERS}


def test_an_unclear_negation_filters_nothing() -> None:
    graph = shop_graph()
    unclear = where_parameters("orders with total amount not much over 7", graph)
    assert not WhereOperator(graph).applies_to(FULL_ORDERS, unclear)
    clear = where_parameters("orders with total amount not over 7", graph)
    built, values = WhereOperator(graph).apply_with_values(FULL_ORDERS, clear)
    assert values == {"value1": 7}
    assert built.value_slots[-1].operators == ("<=",)


def test_measure_named_after_looks_only_after_the_value() -> None:
    graph = counted_graph()
    shown = {COUNT_ORDERS}
    after = "customers with orders over 100 in total amount"
    value = where_parameters(after, graph)["value"]
    assert measure_named_after(graph, shown, value, after)
    before = "total amount of customers with orders over 100"
    value = where_parameters(before, graph)["value"]
    assert not measure_named_after(graph, shown, value, before)
    assert not measure_named_after(None, shown, value, after)


@pytest.mark.parametrize(
    "question",
    [
        "shipped orders",
        "pending orders",
        "all shipped orders",
        "the shipped orders of each customer",
        "March 2024 orders",
        "customers with March 2024 orders",
    ],
)
def test_a_date_or_label_before_a_table_keeps_its_filter(question: str) -> None:
    graph = shop_graph()
    parameters = where_parameters(question, graph)
    assert WhereOperator(graph).applies_to(FULL_ORDERS, parameters), question


@pytest.mark.parametrize(
    "question",
    [
        "customers with orders over 100 dollars",
        "customers with orders over 100 USD",
        "customers with more than 7 euros orders",
        "customers whose orders are over 100 pounds",
    ],
)
def test_a_currency_word_after_the_number_never_binds_a_count(question: str) -> None:
    assert not applies(OPEN, question), question
    value = where_parameters(question, counted_graph())["value"]
    assert is_money(question, value), question


def test_a_word_that_only_starts_like_a_currency_is_no_money() -> None:
    for question in ("over 100 dollarsx", "more than 2 pounding orders"):
        value = where_parameters(question, counted_graph())["value"]
        assert not is_money(question, value), question


def test_money_before_a_table_keeps_its_filter() -> None:
    graph = shop_graph()
    for question in ("$7 orders", "7.50 orders", "7.00 orders"):
        parameters = where_parameters(question, graph)
        assert WhereOperator(graph).applies_to(FULL_ORDERS, parameters), question
