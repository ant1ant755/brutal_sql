"""ANT-118: WHERE reads a count column's bare counted noun ("complaints").

The graph adds derived count nodes to the hand-built shop graph, as
extend_with_derived_nodes does on joins_shop.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.test_where import (
    CUSTOMER_ATTRIBUTES,
    FULL_ORDERS,
    ORDERS_NODE,
    where_parameters,
)
from brutal_sql.runtime.operators.test_where_binding import OPEN, UNDER_MANAGER
from brutal_sql.runtime.operators.where_columns import (
    FAR,
    counted_noun,
    counted_noun_distance,
    named_elsewhere,
    value_span,
)

ORDER_ITEMS_EXAMPLE = "orders with more than 1 order items"
COMPLAINTS_EXAMPLE = "orders with more than 1 complaints"


def count_node(name: str, key: str, column: str) -> EntityNode:
    """Return a derived count node: a key and one COUNT measure."""
    counted = column.removeprefix("count_")
    return EntityNode(
        name,
        [
            EntityAttribute(key, key, ColumnRole.KEY),
            EntityAttribute(column, f"number of {counted}", ColumnRole.MEASURE),
        ],
    )


def counted_graph() -> Graph:
    """Return orders, customer, employee and three derived count nodes."""
    employee = [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("manager_id", "manager_id", ColumnRole.KEY),
        EntityAttribute("salary", "salary", ColumnRole.MEASURE),
    ]
    return Graph(
        "shop",
        [
            ORDERS_NODE,
            EntityNode("customer", CUSTOMER_ATTRIBUTES, primary_key=("id",)),
            EntityNode("employee", employee, primary_key=("id",)),
            count_node("orders_by_customer", "customer_id", "count_orders"),
            count_node("order_items_by_order", "order_id", "count_order_items"),
            count_node("complaints_by_order", "order_id", "count_complaints"),
        ],
    )


def applies(candidate: Candidate, question: str) -> bool:
    """Return True if WHERE applies the question's first value to candidate."""
    graph = counted_graph()
    parameters = where_parameters(question, graph)
    return WhereOperator(graph).applies_to(candidate, parameters)


def test_counted_noun_of_a_count_column() -> None:
    assert counted_noun("count_order_items") == "order items"
    assert counted_noun("count_complaints") == "complaints"


def test_counted_noun_of_other_columns_is_none() -> None:
    for column in ("total_amount", "agg1", "count_", "account_id", "id"):
        assert counted_noun(column) is None, column


def test_the_ticket_examples_do_not_bind_the_orders_count_slot() -> None:
    assert not applies(OPEN, ORDER_ITEMS_EXAMPLE)
    assert not applies(OPEN, COMPLAINTS_EXAMPLE)


def test_the_ant_96_positive_cases_still_bind() -> None:
    assert applies(OPEN, "customers with more than 1 orders")
    assert applies(UNDER_MANAGER, "employees under manager 2")


def test_a_counted_noun_before_the_value_does_not_claim_it() -> None:
    assert applies(FULL_ORDERS, "total amount of orders over 100")
    assert applies(OPEN, "order items of customers with more than 1 orders")


def test_a_counted_noun_after_the_value_claims_it_from_a_measure() -> None:
    assert applies(FULL_ORDERS, "orders with total amount more than 100")
    assert not applies(FULL_ORDERS, "customers with more than 1 orders")
    assert not applies(FULL_ORDERS, COMPLAINTS_EXAMPLE)


def test_near_miss_nouns_are_not_counted_nouns() -> None:
    graph = counted_graph()
    shown = {OPEN.value_slots[0].column}
    for question in (
        "orders with more than 1 complaint",
        "orders with more than 1 items",
        "orders with more than 1 order",
        "orders with more than 1 complaintss",
    ):
        value = where_parameters(question, graph)["value"]
        assert not named_elsewhere(graph, shown, value, question), question


def test_counted_nouns_are_only_read_with_a_graph_and_question() -> None:
    value = where_parameters(COMPLAINTS_EXAMPLE, counted_graph())["value"]
    shown = {OPEN.value_slots[0].column}
    assert named_elsewhere(counted_graph(), shown, value, COMPLAINTS_EXAMPLE)
    assert not named_elsewhere(None, shown, value, COMPLAINTS_EXAMPLE)
    assert not named_elsewhere(counted_graph(), shown, value, None)


def test_a_counted_noun_claims_the_value_only_right_after_it() -> None:
    for question in (
        "total amount over 100 for orders",
        "orders with total amount over 100 and complaints",
        "total amount of orders more than 100 with complaints",
        "orders with total amount more than 100 and complaints",
        "orders with amount more than 100 and complaints",
    ):
        assert applies(FULL_ORDERS, question), question


def test_counted_noun_distance_needs_only_spaces_after_the_value() -> None:
    question = "orders with more than 1  complaints"
    value = where_parameters(question, counted_graph())["value"]
    words = value_span(value)
    assert counted_noun_distance(question, "count_complaints", words) == 2
    assert counted_noun_distance(question, "count_orders", words) == FAR
    assert counted_noun_distance(question, "total_amount", words) == FAR
    far = "orders with more than 1 and complaints"
    far_words = value_span(where_parameters(far, counted_graph())["value"])
    assert counted_noun_distance(far, "count_complaints", far_words) == FAR


def test_a_slot_noun_before_or_away_from_the_value_does_not_bind() -> None:
    for question in (
        "orders costing more than 100 that have order items",
        "orders worth more than 100 from customers with complaints",
        "orders more than 3",
        "customers with more than 3 big orders",
    ):
        assert not applies(OPEN, question), question
    assert applies(OPEN, "customers with number of orders more than 3")
