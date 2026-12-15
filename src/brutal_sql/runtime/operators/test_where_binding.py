"""Tests for binding a value to a candidate's own open value slot (ANT-96)."""

import dataclasses

from brutal_sql.candidates import fill_candidate
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator, bind_open_slot, has_open_slot
from brutal_sql.runtime.operators.test_where import (
    FULL_ORDERS,
    shop_graph,
    where_parameters,
)
from brutal_sql.runtime.test_operator import MORE_THAN

OPEN = MORE_THAN
"""customer with number of orders greater than ___., value1 allows ">"."""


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
    parameters = where_parameters("more than 3")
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
