"""Negative tests for the compare-overall operator (ANT-100)."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import TableColumn, ValueSlot
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    CompareOverallOperator,
    TopNPerGroupOperator,
    extreme_hint,
)
from brutal_sql.runtime.operators.test_compare_overall import (
    OPERATOR,
    ORDERS,
    TWO_MEASURES,
    compare_parameters,
    make_hint,
)
from brutal_sql.runtime.operators.test_overall_value import staff_graph
from brutal_sql.runtime.operators.test_top_n_per_group import group_parameters
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    orders_candidate,
    shop_graph,
)
from brutal_sql.sentences import BLANK

ABOVE = "orders above the average amount"
LEFT_ORDERS = Candidate(
    candidate_id="customer+orders[left]/v1/r:customer",
    sentence="customer placed orders if any, with total amount.",
    sql_template='SELECT "customer"."id", "orders"."total_amount"\n'
    'FROM "shop"."customer" AS "customer"\n'
    'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = '
    '"customer"."id"',
    slots=(),
    tree_key="customer+orders[left]",
    shape_id="",
    output_columns=("customer.id", "orders.total_amount"),
)


def test_does_not_apply_without_a_measure_in_output() -> None:
    no_measure = orders_candidate("id", "status", "ordered_at")
    parameters = compare_parameters(ABOVE)
    assert OPERATOR.applies_to(no_measure, parameters) is False
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(no_measure, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(no_measure, parameters)


@pytest.mark.parametrize("candidate", [COUNT_BY_CUSTOMER, AGG_BY_STATUS])
def test_does_not_apply_to_an_aggregation(candidate: Candidate) -> None:
    parameters = compare_parameters("customers with number of orders above average")
    assert OPERATOR.applies_to(candidate, parameters) is False


def test_does_not_compare_a_measure_the_question_does_not_mean() -> None:
    only_discount = orders_candidate("id", "discount")
    parameters = compare_parameters("orders with total amount above average")
    assert OPERATOR.applies_to(only_discount, parameters) is False
    assert OPERATOR.applies_to(only_discount, compare_parameters(ABOVE)) is False


def test_does_not_guess_between_unnamed_measures() -> None:
    assert OPERATOR.applies_to(TWO_MEASURES, compare_parameters(ABOVE)) is False


@pytest.mark.parametrize(
    "hint",
    [
        make_hint(comparison=">", function="MAX"),
        make_hint(comparison="<", function="MIN"),
        make_hint(comparison=">", function="SUM"),
        make_hint(comparison="> 1 OR 1=1 --", function="AVG"),
        make_hint(comparison=">", function="AVG); DROP TABLE x; --"),
        make_hint(function="AVG"),
        make_hint(comparison=[">"]),
        make_hint(comparison=">", column=3),
        make_hint(comparison=">", column="orders.ordered_at"),
        make_hint(comparison=">", column='orders.total_amount" --'),
    ],
)
def test_bad_hint_parameters_do_not_apply(hint: Hint) -> None:
    assert OPERATOR.applies_to(ORDERS, {"hint": hint, "question": ABOVE}) is False


@pytest.mark.parametrize("question", [3, b"above average", ["above"]])
def test_a_question_that_is_not_text_does_not_apply(question: object) -> None:
    hint = make_hint(comparison=">")
    assert OPERATOR.applies_to(ORDERS, {"hint": hint, "question": question}) is False


def test_no_hint_does_not_apply() -> None:
    assert OPERATOR.applies_to(ORDERS, {"question": ABOVE}) is False


@pytest.mark.parametrize("hint", ["above average", {"comparison": ">"}])
def test_a_hint_that_is_not_a_hint_raises(hint: object) -> None:
    with pytest.raises(OperatorError, match="must be a 'compare_overall' Hint"):
        OPERATOR.applies_to(ORDERS, {"hint": hint})


def test_a_hint_of_another_operator_raises() -> None:
    other = dataclasses.replace(make_hint(comparison=">"), operator="where")
    with pytest.raises(OperatorError, match="must be a 'compare_overall' Hint"):
        OPERATOR.applies_to(ORDERS, {"hint": other})


def test_bad_candidate_parameters_or_graph_raise() -> None:
    with pytest.raises(OperatorError, match="expected a Candidate"):
        OPERATOR.applies_to("orders", {})
    with pytest.raises(OperatorError, match="parameters must be a mapping"):
        OPERATOR.applies_to(ORDERS, [])
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        CompareOverallOperator("shop")


def test_a_column_on_the_nullable_side_of_a_left_join_is_not_compared() -> None:
    parameters = compare_parameters(ABOVE)
    assert OPERATOR.applies_to(LEFT_ORDERS, parameters) is False
    inner = dataclasses.replace(
        LEFT_ORDERS, sql_template=LEFT_ORDERS.sql_template.replace("LEFT ", "")
    )
    assert OPERATOR.applies_to(inner, parameters) is True


def salary_candidate(table: str) -> Candidate:
    """Return a plain candidate showing table.salary of the staff graph."""
    return Candidate(
        candidate_id=f"{table}[]/v1/r:{table}",
        sentence=f"{table}, with salary.",
        sql_template=f'SELECT "{table}"."salary"\nFROM "staff"."employee" AS "{table}"',
        slots=(),
        tree_key=f"{table}[]",
        shape_id="",
        output_columns=(f"{table}.salary",),
    )


def test_a_mirror_column_is_not_compared() -> None:
    operator = CompareOverallOperator(staff_graph())
    parameters = compare_parameters("staff with salary above average")
    assert operator.applies_to(salary_candidate("managers"), parameters) is False
    assert operator.applies_to(salary_candidate("employee"), parameters) is True


def test_a_wrapped_top_n_template_is_not_compared() -> None:
    question = "latest 2 orders per customer above the average amount"
    orders = orders_candidate("id", "customer_id", "ordered_at", "total_amount")
    ranked = TopNPerGroupOperator(shop_graph()).apply(
        orders, group_parameters(question)
    )
    assert OPERATOR.applies_to(ranked, compare_parameters(question)) is False


def test_a_candidate_with_an_open_value_slot_is_not_compared() -> None:
    slot = ValueSlot("value1", TableColumn("orders", "total_amount"), operators=(">",))
    open_orders = dataclasses.replace(
        ORDERS,
        sentence=f"orders with total amount greater than {BLANK}.",
        sql_template=ORDERS.sql_template
        + '\nWHERE "orders"."total_amount" {op1} {value1}',
        slots=("value1",),
        value_slots=(slot,),
    )
    assert OPERATOR.applies_to(open_orders, compare_parameters(ABOVE)) is False


def test_a_date_column_is_never_compared() -> None:
    dates = orders_candidate("id", "ordered_at")
    hint = make_hint(comparison=">", column="orders.ordered_at")
    assert OPERATOR.applies_to(dates, {"hint": hint}) is False
    assert OPERATOR.applies_to(dates, compare_parameters(ABOVE)) is False


def test_the_highest_of_an_unnamed_measure_is_not_a_guess() -> None:
    question = "customer with the most orders"
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    parameters = {"hint": extreme_hint(order), "question": question}
    assert OPERATOR.applies_to(ORDERS, parameters) is False
    assert OPERATOR.applies_to(ORDERS, {"hint": make_hint(function="MAX")}) is False


def test_an_average_count_does_not_fall_back_to_the_only_measure() -> None:
    question = "customers with above average number of orders"
    assert OPERATOR.applies_to(ORDERS, compare_parameters(question)) is False
