"""Negative tests for the compare-group operator (ANT-101)."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import TableColumn, ValueSlot
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    CompareGroupOperator,
    OrderLimitOperator,
    TopNPerGroupOperator,
    WhereOperator,
)
from brutal_sql.runtime.operators.compare_group_rules import has_own_name
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_compare_group import (
    ABOVE,
    OPERATOR,
    ORDERS,
    compare_group_parameters,
    make_group_hint,
)
from brutal_sql.runtime.operators.test_compare_overall_negative import LEFT_ORDERS
from brutal_sql.runtime.operators.test_order_limit import order_parameters
from brutal_sql.runtime.operators.test_top_n_per_group import group_parameters
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    orders_candidate,
    shop_graph,
    where_parameters,
)

ORDERS_TOTAL = "orders.total_amount"


def test_does_not_apply_without_a_hint_and_raises_on_apply() -> None:
    assert OPERATOR.applies_to(ORDERS, {"question": ABOVE}) is False
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(ORDERS, {"question": ABOVE})
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(ORDERS, {})


def test_callers_mistakes_raise() -> None:
    overall = next(h for h in read_hints(ABOVE) if h.operator == "compare_overall")
    with pytest.raises(OperatorError, match="'compare_group' Hint"):
        OPERATOR.applies_to(ORDERS, {"hint": overall})
    with pytest.raises(OperatorError, match="'compare_group' Hint"):
        OPERATOR.applies_to(ORDERS, {"hint": {"comparison": ">"}})
    with pytest.raises(OperatorError, match="expected a Candidate"):
        OPERATOR.applies_to("orders", compare_group_parameters(ABOVE))
    with pytest.raises(OperatorError, match="parameters must be a mapping"):
        OPERATOR.applies_to(ORDERS, [])
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        CompareGroupOperator("shop")


def test_above_average_without_a_partition_is_not_per_group() -> None:
    question = "orders with total amount above average"
    assert OPERATOR.applies_to(ORDERS, compare_group_parameters(question)) is False


@pytest.mark.parametrize(
    "parameters",
    [
        {"comparison": "=", "function": "AVG", "partition": "customer"},
        {"comparison": ">", "function": "MAX", "partition": "customer"},
        {"comparison": ">", "function": "SUM", "partition": "customer"},
        {"comparison": "> 1 OR 1=1", "function": "AVG", "partition": "customer"},
        {"comparison": ">", "function": "AVG", "partition": " "},
        {"comparison": ">", "function": "AVG", "partition": 3},
        {"comparison": ">", "function": "AVG", "partition": "customer", "column": 1},
        {"comparison": ">", "function": "AVG", "partition": "planet"},
        {"comparison": ">", "partition": "customer"},
        {"comparison": "BETWEEN"},
        {"function": "AVG", "partition": "customer"},
    ],
)
def test_bad_hint_parameters_do_not_apply(parameters: dict) -> None:
    assert OPERATOR.applies_to(ORDERS, {"hint": make_group_hint(**parameters)}) is False


def test_a_question_that_is_not_text_does_not_apply() -> None:
    hint = compare_group_parameters(ABOVE)["hint"]
    assert OPERATOR.applies_to(ORDERS, {"hint": hint, "question": 5}) is False


@pytest.mark.parametrize("candidate", [COUNT_BY_CUSTOMER, AGG_BY_STATUS])
def test_does_not_apply_to_an_aggregation(candidate: Candidate) -> None:
    question = "orders with number of orders above average per customer"
    assert OPERATOR.applies_to(candidate, compare_group_parameters(question)) is False
    assert OPERATOR.applies_to(candidate, compare_group_parameters(ABOVE)) is False


def test_does_not_apply_without_the_partition_or_measure_in_output() -> None:
    no_partition = orders_candidate("id", "total_amount")
    no_measure = orders_candidate("id", "customer_id", "ordered_at")
    parameters = compare_group_parameters(ABOVE)
    assert OPERATOR.applies_to(no_partition, parameters) is False
    assert OPERATOR.applies_to(no_measure, parameters) is False


def test_one_row_groups_and_the_measure_as_partition_do_not_apply() -> None:
    question = "orders with total amount above average per order"
    assert OPERATOR.applies_to(ORDERS, compare_group_parameters(question)) is False
    discount = orders_candidate("id", "discount", "total_amount")
    hint = make_group_hint(
        comparison=">", function="AVG", partition="discount", column="orders.discount"
    )
    assert OPERATOR.applies_to(discount, {"hint": hint}) is False


def test_a_narrowed_candidate_is_not_compared() -> None:
    question = "orders with total amount more than 5 above average per customer"
    filtered = WhereOperator(shop_graph()).apply(ORDERS, where_parameters(question))
    parameters = compare_group_parameters(question)
    assert OPERATOR.applies_to(filtered, parameters) is False


def test_ordered_and_wrapped_candidates_are_not_compared() -> None:
    question = "latest 2 orders per customer above average amount"
    dated = orders_candidate("id", "customer_id", "ordered_at", "total_amount")
    ordered = OrderLimitOperator(shop_graph()).apply(dated, order_parameters(question))
    ranked = TopNPerGroupOperator(shop_graph()).apply(dated, group_parameters(question))
    parameters = compare_group_parameters(question)
    assert OPERATOR.applies_to(dated, parameters) is True
    assert OPERATOR.applies_to(ordered, parameters) is False
    assert OPERATOR.applies_to(ranked, parameters) is False
    grouped = OPERATOR.apply(dated, parameters)
    assert OPERATOR.applies_to(grouped, parameters) is False


def test_a_candidate_with_an_open_value_slot_is_not_compared() -> None:
    slot = ValueSlot("value1", TableColumn("orders", "total_amount"), operators=(">",))
    open_orders = dataclasses.replace(
        ORDERS,
        sql_template=ORDERS.sql_template
        + '\nWHERE "orders"."total_amount" {op1} {value1}',
        slots=("value1",),
        value_slots=(slot,),
    )
    parameters = compare_group_parameters(ABOVE)
    assert OPERATOR.applies_to(open_orders, parameters) is False


def test_a_left_joined_measure_is_not_compared() -> None:
    question = "customer with total amount above average per customer"
    assert OPERATOR.applies_to(LEFT_ORDERS, compare_group_parameters(question)) is False


def test_a_shared_column_name_or_group_avg_column_is_refused() -> None:
    item = output_items(shop_graph(), ORDERS)[2]
    shared = dataclasses.replace(
        ORDERS, output_columns=("orders.id", "customer.total_amount", ORDERS_TOTAL)
    )
    taken = dataclasses.replace(
        ORDERS, output_columns=("orders.id", "x.group_avg", ORDERS_TOTAL)
    )
    assert has_own_name(ORDERS, item) is True
    assert has_own_name(shared, item) is False
    assert has_own_name(taken, item) is False


def test_column_form_without_two_columns_of_one_kind_does_not_apply() -> None:
    hint = Hint("compare_group", {"comparison": ">"}, (), "test")
    assert OPERATOR.applies_to(ORDERS, {"hint": hint, "question": ABOVE}) is False
