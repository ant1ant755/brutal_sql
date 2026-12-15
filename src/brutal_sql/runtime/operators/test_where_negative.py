"""Negative tests for the WHERE operator (ANT-96): it does not apply, or raises."""

import dataclasses
from decimal import Decimal

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import OperatorError
from brutal_sql.runtime.operators import WhereOperator, split_select_items
from brutal_sql.runtime.operators.test_where import (
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    ORDERS_FROM,
    orders_candidate,
    shop_graph,
    where_parameters,
)
from brutal_sql.runtime.operators.where import read_parameters
from brutal_sql.runtime.operators.where_filter import next_slot_number
from brutal_sql.runtime.test_operator import MORE_THAN


def test_does_not_apply_when_no_output_column_fits_a_date() -> None:
    candidate = orders_candidate("id", "total_amount")
    parameters = where_parameters("orders after March 2024")
    operator = WhereOperator(shop_graph())
    assert operator.applies_to(candidate, parameters) is False
    with pytest.raises(OperatorError, match="does not apply"):
        operator.apply(candidate, parameters)
    with pytest.raises(OperatorError, match="does not apply"):
        operator.apply_with_values(candidate, parameters)


def test_does_not_apply_when_no_output_column_fits_a_number() -> None:
    candidate = orders_candidate("id", "customer_id", "status", "ordered_at")
    parameters = where_parameters("orders with more than 100")
    assert WhereOperator(shop_graph()).applies_to(candidate, parameters) is False


def test_does_not_apply_when_the_enum_label_is_not_on_the_candidate() -> None:
    candidate = orders_candidate("id", "total_amount")
    parameters = where_parameters("orders with status pending")
    assert WhereOperator(shop_graph()).applies_to(candidate, parameters) is False


def test_does_not_apply_to_an_enum_with_an_order_comparison() -> None:
    parameters = where_parameters("status more than pending")
    assert parameters["value"].comparison == ">"
    assert WhereOperator(shop_graph()).applies_to(FULL_ORDERS, parameters) is False


def test_does_not_apply_to_a_date_on_an_aggregate_or_without_a_value() -> None:
    operator = WhereOperator(shop_graph())
    parameters = where_parameters("after March 2024")
    assert operator.applies_to(COUNT_BY_CUSTOMER, parameters) is False
    assert operator.applies_to(FULL_ORDERS, {}) is False
    assert operator.applies_to(FULL_ORDERS, {"question": "orders"}) is False


def test_does_not_apply_to_a_recursive_template() -> None:
    recursive = Candidate(
        candidate_id="employee/recursive",
        sentence="employee under a manager.",
        sql_template='WITH RECURSIVE "t" AS (SELECT 1)\nSELECT "orders"."total_amount"'
        f"\n{ORDERS_FROM}",
        slots=(),
        tree_key="employee[]",
        shape_id="",
        output_columns=("orders.total_amount",),
    )
    parameters = where_parameters("more than 5")
    assert WhereOperator(shop_graph()).applies_to(recursive, parameters) is False


def test_wrong_parameter_types_raise_without_repeating_them() -> None:
    operator = WhereOperator(shop_graph())
    secret = "s3cret-literal-9271"
    for parameters in ({"value": secret}, {"value": None, "question": 9271}):
        with pytest.raises(OperatorError) as raised:
            operator.applies_to(FULL_ORDERS, parameters)
        assert secret not in str(raised.value), "error repeats a parameter"
        assert "9271" not in str(raised.value), "error repeats a parameter"


def test_bad_graph_or_candidate_raises() -> None:
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        WhereOperator("shop")  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="expected a Candidate"):
        WhereOperator(shop_graph()).applies_to("orders", {})  # type: ignore[arg-type]


def test_decimal_values_are_bound_as_they_are() -> None:
    operator = WhereOperator(shop_graph())
    parameters = where_parameters("total amount below 7.50")
    _, values = operator.apply_with_values(FULL_ORDERS, parameters)
    assert values == {"value1": Decimal("7.50")}


def test_read_parameters_gives_none_for_missing_entries() -> None:
    assert read_parameters({}) == (None, None)
    value = where_parameters("more than 5")["value"]
    assert read_parameters({"value": value, "question": "q"}) == (value, "q")


def test_next_slot_number_follows_existing_value_slots() -> None:
    assert next_slot_number(FULL_ORDERS) == 1
    assert next_slot_number(MORE_THAN) == 2


def test_split_select_items_of_an_empty_list_is_empty() -> None:
    assert split_select_items("") == []
    assert split_select_items(" , ") == []


def test_a_column_on_the_nullable_side_of_a_left_join_is_not_filtered() -> None:
    candidate = Candidate(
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
    parameters = where_parameters("total amount more than 5")
    assert WhereOperator(shop_graph()).applies_to(candidate, parameters) is False
    inner = dataclasses.replace(
        candidate, sql_template=candidate.sql_template.replace("LEFT JOIN", "JOIN")
    )
    assert WhereOperator(shop_graph()).applies_to(inner, parameters) is True
