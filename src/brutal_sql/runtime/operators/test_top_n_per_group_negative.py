"""Negative tests for the top-N-per-group operator (ANT-99)."""

import dataclasses

import pytest

from brutal_sql.graph import TableColumn, ValueSlot
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    OrderLimitOperator,
    TopNPerGroupOperator,
    WhereOperator,
)
from brutal_sql.runtime.operators.sql_clauses import BIGINT_MAX
from brutal_sql.runtime.operators.test_order_limit import order_parameters
from brutal_sql.runtime.operators.test_top_n_per_group import (
    OPERATOR,
    ORDERS,
    group_parameters,
    make_hint,
)
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    orders_candidate,
    shop_graph,
    where_parameters,
)
from brutal_sql.sentences import BLANK

LATEST = "latest 2 orders per customer"


def with_hint(**parameters: object) -> dict[str, object]:
    """Return parameters with a hand-made hint and the LATEST question."""
    return {"hint": make_hint(**parameters), "question": LATEST}


def test_does_not_apply_when_partition_column_not_in_output() -> None:
    without_customer = orders_candidate("id", "ordered_at", "total_amount")
    parameters = group_parameters(LATEST)
    assert not OPERATOR.applies_to(without_customer, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(without_customer, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(without_customer, parameters)


@pytest.mark.parametrize(
    "question", ["latest 2 orders per region", "latest 2 orders for each product"]
)
def test_does_not_apply_when_no_column_is_the_partition(question: str) -> None:
    assert not OPERATOR.applies_to(ORDERS, group_parameters(question))


def test_does_not_apply_without_a_sort_column() -> None:
    no_date = orders_candidate("id", "customer_id", "total_amount")
    assert not OPERATOR.applies_to(no_date, group_parameters(LATEST))
    unnamed = group_parameters("top 2 orders per customer")
    assert not OPERATOR.applies_to(ORDERS, unnamed)


def test_does_not_apply_when_partition_is_the_sort_column() -> None:
    question = "latest 2 orders per ordered at"
    assert not OPERATOR.applies_to(ORDERS, group_parameters(question))


def test_does_not_apply_per_the_key_of_a_lone_table() -> None:
    assert not OPERATOR.applies_to(ORDERS, group_parameters("latest 2 per order"))


def test_does_not_apply_without_a_hint() -> None:
    assert not OPERATOR.applies_to(ORDERS, {})
    assert not OPERATOR.applies_to(ORDERS, {"question": LATEST})


@pytest.mark.parametrize("n", [0, -1, True, 2.0, "2", None, BIGINT_MAX + 1, 10**40])
def test_bad_n_does_not_apply(n: object) -> None:
    parameters = with_hint(direction="DESC", n=n, partition="customer")
    assert not OPERATOR.applies_to(ORDERS, parameters)


@pytest.mark.parametrize("direction", ["desc", "DOWN", "DESC; DROP", None, 1])
def test_direction_outside_the_allowlist_does_not_apply(direction: object) -> None:
    parameters = with_hint(direction=direction, n=2, partition="customer")
    assert not OPERATOR.applies_to(ORDERS, parameters)


@pytest.mark.parametrize("partition", [None, "", "  ", 3, ["customer"]])
def test_bad_partition_does_not_apply(partition: object) -> None:
    parameters = with_hint(direction="DESC", n=2, partition=partition)
    assert not OPERATOR.applies_to(ORDERS, parameters)
    assert not OPERATOR.applies_to(ORDERS, with_hint(direction="DESC", n=2))


@pytest.mark.parametrize("question", [3, b"latest 2", ["latest 2 orders"]])
def test_question_that_is_not_a_string_does_not_apply(question: object) -> None:
    hint = group_parameters(LATEST)["hint"]
    assert not OPERATOR.applies_to(ORDERS, {"hint": hint, "question": question})


def test_n_too_large_for_sql_from_the_question_does_not_apply() -> None:
    question = "latest 99999999999999999999 orders per customer"
    assert not OPERATOR.applies_to(ORDERS, group_parameters(question))


def test_does_not_apply_to_sorted_wrapped_or_single_row_templates() -> None:
    parameters = group_parameters(LATEST)
    sorted_sql = ORDERS.sql_template + '\nORDER BY "orders"."id" ASC'
    wrapped = OPERATOR.apply(ORDERS, parameters)
    single_row = dataclasses.replace(
        AGG_BY_STATUS, sql_template=AGG_BY_STATUS.sql_template.split("\nGROUP")[0]
    )
    for candidate in (
        dataclasses.replace(ORDERS, sql_template=sorted_sql),
        wrapped,
        single_row,
    ):
        assert not OPERATOR.applies_to(candidate, parameters)


def test_does_not_apply_with_an_output_column_named_rn() -> None:
    columns = ORDERS.output_columns[:-1] + ("orders.rn",)
    rn = dataclasses.replace(ORDERS, output_columns=columns)
    assert OPERATOR.applies_to(ORDERS, group_parameters(LATEST))
    assert not OPERATOR.applies_to(rn, group_parameters(LATEST))


def test_does_not_apply_to_a_candidate_with_an_open_value_slot() -> None:
    slot = ValueSlot("value1", TableColumn("orders", "total_amount"), operators=(">",))
    bound = dataclasses.replace(
        ORDERS,
        sentence="orders with total amount greater than 100.",
        sql_template=ORDERS.sql_template
        + '\nWHERE "orders"."total_amount" {op1} {value1}',
        slots=("value1",),
        value_slots=(slot,),
    )
    open_slot = dataclasses.replace(bound, sentence=f"orders, total amount > {BLANK}.")
    assert OPERATOR.applies_to(bound, group_parameters(LATEST))
    assert not OPERATOR.applies_to(open_slot, group_parameters(LATEST))


def test_other_operators_do_not_stack_on_a_ranked_candidate() -> None:
    graph = shop_graph()
    ranked = OPERATOR.apply(ORDERS, group_parameters(LATEST))
    question = "latest 2 orders with total amount more than 100"
    assert not WhereOperator(graph).applies_to(ranked, where_parameters(question))
    assert not OrderLimitOperator(graph).applies_to(ranked, order_parameters(question))


def test_hint_of_another_operator_raises() -> None:
    order_hint = next(h for h in read_hints(LATEST) if h.operator == "order_limit")
    with pytest.raises(OperatorError, match="top_n_per_group"):
        OPERATOR.applies_to(ORDERS, {"hint": order_hint})
    with pytest.raises(OperatorError, match="top_n_per_group"):
        OPERATOR.applies_to(ORDERS, {"hint": "latest 2 per customer"})


def test_wrong_operator_input_raises() -> None:
    with pytest.raises(OperatorError, match="Candidate"):
        OPERATOR.applies_to("orders", group_parameters(LATEST))
    with pytest.raises(OperatorError, match="mapping"):
        OPERATOR.applies_to(ORDERS, [("hint", None)])
    with pytest.raises(OperatorError, match="Graph"):
        TopNPerGroupOperator("shop")
