"""Negative tests for the ORDER BY and LIMIT operator (ANT-98)."""

import dataclasses

import pytest

from brutal_sql.runtime import OperatorError, read_hints
from brutal_sql.runtime.operators import OrderLimitOperator
from brutal_sql.runtime.operators.test_order_columns import sort_name
from brutal_sql.runtime.operators.test_order_limit import (
    OPERATOR,
    make_hint,
    order_parameters,
)
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    FULL_ORDERS,
    ORDERS_FROM,
    orders_candidate,
)


def test_does_not_apply_without_a_date_column_for_latest() -> None:
    candidate = orders_candidate("id", "total_amount")
    parameters = order_parameters("latest 2 orders")
    assert OPERATOR.applies_to(candidate, parameters) is False
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(candidate, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(candidate, parameters)


def test_does_not_apply_without_a_named_measure() -> None:
    parameters = order_parameters("top 3 orders")
    assert OPERATOR.applies_to(FULL_ORDERS, parameters) is False


def test_does_not_apply_to_a_single_row_aggregation() -> None:
    single = dataclasses.replace(
        AGG_BY_STATUS,
        sql_template=f'SELECT {{agg1}}("orders"."total_amount") AS "agg1"\n'
        f"{ORDERS_FROM}",
        output_columns=("agg1",),
    )
    assert sort_name(single, "the most total amount") is None
    parameters = order_parameters("the highest total amount")
    assert OPERATOR.applies_to(single, parameters) is False


def test_does_not_apply_with_a_sort_column_not_in_the_output() -> None:
    hint = make_hint(direction="DESC", sort_column="agg7")
    assert OPERATOR.applies_to(AGG_BY_STATUS, {"hint": hint}) is False


def test_does_not_apply_to_sorted_or_wrapped_templates() -> None:
    parameters = order_parameters("latest 2 orders")
    for extra in ("LIMIT 10", 'ORDER BY "orders"."id"', "FETCH FIRST 1 ROWS ONLY"):
        sorted_already = dataclasses.replace(
            FULL_ORDERS, sql_template=f"{FULL_ORDERS.sql_template}\n{extra}"
        )
        assert OPERATOR.applies_to(sorted_already, parameters) is False
    wrapped = dataclasses.replace(
        FULL_ORDERS, sql_template=f"WITH x AS (SELECT 1)\n{FULL_ORDERS.sql_template}"
    )
    assert OPERATOR.applies_to(wrapped, parameters) is False


def test_does_not_apply_without_a_hint() -> None:
    assert OPERATOR.applies_to(FULL_ORDERS, {}) is False
    assert OPERATOR.applies_to(FULL_ORDERS, {"question": "latest orders"}) is False


@pytest.mark.parametrize("n", [0, -1, -100])
def test_n_below_1_raises(n: int) -> None:
    parameters = {"hint": make_hint(direction="DESC", n=n)}
    with pytest.raises(OperatorError, match="n must be a whole number"):
        OPERATOR.applies_to(FULL_ORDERS, parameters)
    with pytest.raises(OperatorError, match="n must be a whole number"):
        OPERATOR.apply(FULL_ORDERS, parameters)


@pytest.mark.parametrize("n", [True, 2.0, "2", None])
def test_n_that_is_not_an_int_raises(n: object) -> None:
    parameters = {"hint": make_hint(direction="DESC", n=n)}
    with pytest.raises(OperatorError, match="n must be a whole number"):
        OPERATOR.applies_to(FULL_ORDERS, parameters)


@pytest.mark.parametrize("direction", ["desc", "DESC NULLS FIRST", None, 1])
def test_direction_outside_the_allowlist_raises(direction: object) -> None:
    parameters = {"hint": make_hint(direction=direction)}
    with pytest.raises(OperatorError, match="direction must be one of"):
        OPERATOR.applies_to(FULL_ORDERS, parameters)


def test_hint_without_a_direction_raises() -> None:
    with pytest.raises(OperatorError, match="direction must be one of"):
        OPERATOR.applies_to(FULL_ORDERS, {"hint": make_hint()})


def test_wrong_parameter_types_raise() -> None:
    agg_hint = next(h for h in read_hints("the most") if h.operator == "agg_fill")
    cases = [
        ({"hint": "the most"}, "'hint' must be"),
        ({"hint": agg_hint}, "'hint' must be"),
        ({"hint": make_hint(direction="DESC"), "question": 3}, "'question' must"),
        ({"hint": make_hint(direction="DESC", sort_column=1)}, "'sort_column' must"),
    ]
    for parameters, message in cases:
        with pytest.raises(OperatorError, match=message):
            OPERATOR.applies_to(FULL_ORDERS, parameters)


def test_wrong_operator_input_raises() -> None:
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        OrderLimitOperator("shop")  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="expected a Candidate"):
        OPERATOR.applies_to("orders", {})  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="parameters must be a mapping"):
        OPERATOR.applies_to(FULL_ORDERS, [])  # type: ignore[arg-type]
