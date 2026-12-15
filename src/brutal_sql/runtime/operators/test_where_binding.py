"""Tests for binding a value to a candidate's own open value slot (ANT-96)."""

import dataclasses

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.graph import TableColumn, ValueSlot, ValueType
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator, bind_open_slot, has_open_slot
from brutal_sql.runtime.operators.test_where import (
    FULL_ORDERS,
    shop_graph,
    where_parameters,
)
from brutal_sql.runtime.operators.where_binding import is_named_for_slot, slot_names
from brutal_sql.runtime.test_operator import MORE_THAN

OPEN = MORE_THAN
"""customer with number of orders greater than ___., value1 allows ">"."""
UNDER_MANAGER = Candidate(
    candidate_id="recursive/employee_manager_id_fkey/below",
    sentence="employee reports to managers, at any level, under ___.",
    sql_template='WITH RECURSIVE "r" ("k") AS (SELECT "employee"."id" FROM '
    '"shop"."employee" AS "employee" WHERE "employee"."manager_id" {op1} '
    '{value1})\nSELECT "employee"."id"\nFROM "shop"."employee" AS "employee"',
    slots=("value1",),
    tree_key="employee+managers[recursive]",
    shape_id="",
    output_columns=("employee.id",),
    value_slots=(
        ValueSlot(
            "value1", TableColumn("employee", "manager_id"), ValueType.NUMBER, ("=",)
        ),
    ),
)
"""A recursive candidate whose open slot is the employee key manager_id."""


def test_a_fitting_value_is_bound_to_the_open_slot() -> None:
    parameters = where_parameters("customers with more than 3 orders")
    bound, values = WhereOperator(shop_graph()).apply_with_values(OPEN, parameters)
    assert bound.sql_template == OPEN.sql_template
    assert bound.slots == ("value1",)
    assert bound.sentence == "customer with number of orders greater than 3."
    assert values == {"value1": 3}
    filled = fill_candidate(bound, values=values)
    assert filled.sql.endswith("> %(value1)s") and filled.parameters == values


def test_a_multi_operator_slot_is_narrowed_to_the_value_comparison() -> None:
    slot = dataclasses.replace(OPEN.value_slots[0], operators=(">", ">=", "<"))
    candidate = dataclasses.replace(OPEN, value_slots=(slot,))
    value = where_parameters("at least 2")["value"]
    rewrite = bind_open_slot(candidate, value)
    assert rewrite.value_slots[0].operators == (">=",)
    assert rewrite.bound_values == (("value1", 2),)


def test_a_bound_candidate_is_no_longer_open() -> None:
    parameters = where_parameters("more than 3 orders")
    bound = WhereOperator(shop_graph()).apply(OPEN, parameters)
    assert has_open_slot(OPEN) and not has_open_slot(bound)
    assert not has_open_slot(FULL_ORDERS)


def test_a_value_that_does_not_fit_the_open_slot_does_not_apply() -> None:
    operator = WhereOperator(shop_graph())
    for question in ("at least 3", "exactly 3", "after March 2024", "status pending"):
        parameters = where_parameters(question)
        assert not operator.applies_to(OPEN, parameters), "slot left open"


def test_two_value_slots_with_a_blank_are_not_bound() -> None:
    second = dataclasses.replace(OPEN.value_slots[0], slot_id="value2")
    candidate = dataclasses.replace(
        OPEN,
        sql_template=OPEN.sql_template + " AND x {op2} {value2}",
        slots=("value1", "value2"),
        value_slots=(OPEN.value_slots[0], second),
    )
    value = extract_values("more than 3", shop_graph())[0]
    assert bind_open_slot(candidate, value) is None
    assert bind_open_slot(FULL_ORDERS, value) is None


def test_a_value_named_for_another_column_does_not_fill_the_slot() -> None:
    parameters = where_parameters("orders with total amount more than 100")
    assert WhereOperator(shop_graph()).applies_to(OPEN, parameters) is False
    other_count = where_parameters("customers with more than 2 complaints")
    assert WhereOperator(shop_graph()).applies_to(OPEN, other_count) is False


def test_a_salary_never_fills_an_employee_key() -> None:
    parameters = where_parameters("employees with salary 50000")
    assert WhereOperator(shop_graph()).applies_to(UNDER_MANAGER, parameters) is False


def test_a_named_key_fills_the_recursive_slot() -> None:
    parameters = where_parameters("employees under manager 2")
    operator = WhereOperator(shop_graph())
    bound, values = operator.apply_with_values(UNDER_MANAGER, parameters)
    assert values == {"value1": 2}
    assert bound.sentence == "employee reports to managers, at any level, under 2."


def test_slot_names_and_naming_rule() -> None:
    assert slot_names(OPEN.value_slots[0]) == (
        "count orders",
        "orders",
        "number of orders",
    )
    assert slot_names(UNDER_MANAGER.value_slots[0]) == ("manager id", "manager")
    value = extract_values("more than 3 orders", shop_graph())[0]
    assert is_named_for_slot(OPEN.value_slots[0], value, "more than 3 orders")
    assert not is_named_for_slot(OPEN.value_slots[0], value, "more than 3 items")
