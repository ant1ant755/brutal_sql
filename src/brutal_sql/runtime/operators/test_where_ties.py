"""ANT-123: two count columns with the same noun, equally near, bind neither."""

import dataclasses

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.test_where import where_parameters
from brutal_sql.runtime.operators.test_where_binding import OPEN
from brutal_sql.runtime.operators.test_where_counted_nouns import (
    count_node,
    counted_graph,
)
from brutal_sql.runtime.operators.where_columns import is_unresolved_tie
from brutal_sql.runtime.operators.where_nouns import FAR, resolves_tie

BY_ORDER = TableColumn("order_items_by_order", "count_order_items")
BY_PRODUCT = TableColumn("order_items_by_product", "count_order_items")
COMPLAINTS_BY_ORDER = TableColumn("complaints_by_order", "count_complaints")
COMPLAINTS_BY_CUSTOMER = TableColumn("complaints_by_customer", "count_complaints")
TIE = "orders with more than 1 order items"


def tied_graph() -> Graph:
    """Return counted_graph with a second count of order items and complaints."""
    return Graph(
        "shop",
        [
            *counted_graph().nodes,
            count_node("order_items_by_product", "product_id", "count_order_items"),
            count_node("complaints_by_customer", "customer_id", "count_complaints"),
        ],
    )


def open_slot_on(column: TableColumn) -> Candidate:
    """Return OPEN with its one value slot moved to column."""
    slot = dataclasses.replace(OPEN.value_slots[0], column=column)
    return dataclasses.replace(OPEN, value_slots=(slot,))


def binds(column: TableColumn, question: str) -> bool:
    """Return True if WHERE binds the question's value to a slot on column."""
    graph = tied_graph()
    parameters = where_parameters(question, graph)
    return WhereOperator(graph).applies_to(open_slot_on(column), parameters)


def test_the_named_group_resolves_the_tie() -> None:
    assert binds(BY_ORDER, TIE)
    assert not binds(BY_PRODUCT, TIE)
    assert binds(BY_PRODUCT, "products with more than 1 order items")
    assert not binds(BY_ORDER, "products with more than 1 order items")


def test_a_tie_with_no_group_named_binds_neither() -> None:
    for question in ("more than 1 order items", "items with more than 1 order items"):
        assert not binds(BY_ORDER, question), question
        assert not binds(BY_PRODUCT, question), question


def test_a_tie_with_both_groups_named_binds_neither() -> None:
    question = "orders and products with more than 1 order items"
    assert not binds(BY_ORDER, question)
    assert not binds(BY_PRODUCT, question)


def test_the_noun_itself_never_names_a_group() -> None:
    """The "order" of "order items" is not the group "order"."""
    assert not binds(BY_ORDER, "more than 1 order items")


def test_complaints_tie_between_order_and_customer() -> None:
    assert binds(COMPLAINTS_BY_ORDER, "orders with more than 1 complaints")
    assert not binds(COMPLAINTS_BY_CUSTOMER, "orders with more than 1 complaints")
    assert binds(COMPLAINTS_BY_CUSTOMER, "customers with more than 1 complaints")


def test_a_count_column_with_no_twin_still_binds_without_a_group() -> None:
    assert binds(OPEN.value_slots[0].column, "more than 3 orders")


def test_is_unresolved_tie_needs_a_twin_at_the_same_distance() -> None:
    graph = tied_graph()
    value = where_parameters(TIE, graph)["value"]
    assert is_unresolved_tie(graph, BY_PRODUCT, value, TIE, 1)
    assert not is_unresolved_tie(graph, BY_ORDER, value, TIE, 1)
    assert not is_unresolved_tie(graph, BY_PRODUCT, value, TIE, 0)


def test_is_unresolved_tie_is_false_without_input_or_for_other_columns() -> None:
    graph = tied_graph()
    value = where_parameters(TIE, graph)["value"]
    assert not is_unresolved_tie(None, BY_PRODUCT, value, TIE, 1)
    assert not is_unresolved_tie(graph, BY_PRODUCT, value, None, 1)
    assert not is_unresolved_tie(graph, BY_PRODUCT, value, TIE, FAR)
    amount = TableColumn("orders", "total_amount")
    assert not is_unresolved_tie(graph, amount, value, TIE, 1)


def test_resolves_tie_positive_and_negative() -> None:
    graph = tied_graph()
    assert resolves_tie(TIE, graph, BY_ORDER, [BY_PRODUCT])
    assert not resolves_tie(TIE, graph, BY_PRODUCT, [BY_ORDER])
    assert not resolves_tie("order items", graph, BY_ORDER, [BY_PRODUCT])


def test_resolves_tie_never_resolves_a_twin_with_the_same_or_no_group() -> None:
    graph = tied_graph()
    assert not resolves_tie(TIE, graph, BY_ORDER, [BY_ORDER])
    missing = TableColumn("no_such_table", "count_order_items")
    assert not resolves_tie(TIE, graph, BY_ORDER, [missing])
