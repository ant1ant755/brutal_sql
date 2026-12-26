"""Tests for the window operator's day-gap filter (ANT-122), on the
hand-built shop graph of test_window.py."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.test_window import (
    FROM,
    OPERATOR,
    ORDERS,
    plain,
    shop_graph,
)
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP

GRAPH = shop_graph()
COMPLAINTS = plain(
    ("complaints.id", "complaints.order_id", "complaints.created_at"),
    FROM["complaints"],
)
AFTER_THE = "orders placed more than 30 days after the previous order"
PER_CUSTOMER = "orders placed more than 30 days after their previous order per customer"


def day_gap_parameters(question: str) -> dict:
    """Return the question's window hint, the question and its first number
    as "day_gap"."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    numbers = extract_values(question, GRAPH)
    parameters: dict = {"hint": hint, "question": question}
    if numbers:
        parameters[DAY_GAP] = numbers[0]
    return parameters


def plain_parameters(question: str) -> dict:
    """Return the question's window hint and the question, with no number."""
    parameters = day_gap_parameters(question)
    parameters.pop(DAY_GAP, None)
    return parameters


@pytest.mark.parametrize(
    ("question", "comparison", "number"),
    [
        (AFTER_THE, ">", 30),
        (PER_CUSTOMER, ">", 30),
        ("orders less than 4 days since the previous order", "<", 4),
        ("orders at least 2 days after the previous orders", ">=", 2),
        ("orders at most 9 days since their previous order per customer", "<=", 9),
        ("orders at least 1 day since the previous order", ">=", 1),
    ],
)
def test_the_form_filters_the_gap_in_an_outer_query(
    question: str, comparison: str, number: int
) -> None:
    windowed, values = OPERATOR.apply_with_values(ORDERS, day_gap_parameters(question))
    lines = windowed.sql_template.split("\n")
    assert lines[-2] == ') AS "windowed"'
    assert lines[-1] == 'WHERE "windowed"."days_since_previous" {op1} {value1}'
    assert values == {"value1": number}
    assert windowed.value_slots[-1].operators == (comparison,)
    assert windowed.slots[-1] == "value1"
    assert windowed.candidate_id.endswith("+window:previous_filtered")


def test_the_number_is_bound_never_written_into_the_sql() -> None:
    question = "orders placed more than 937 days after the previous order"
    windowed, values = OPERATOR.apply_with_values(ORDERS, day_gap_parameters(question))
    assert "937" not in windowed.sql_template
    assert values == {"value1": 937}


def test_the_sentence_says_the_gap_and_its_number() -> None:
    windowed = OPERATOR.apply(ORDERS, day_gap_parameters(PER_CUSTOMER))
    assert windowed.sentence.endswith(
        "with more than 30 days since previous order per customer."
    )
    one = OPERATOR.apply(
        ORDERS, day_gap_parameters("orders at least 1 day since the previous order")
    )
    assert one.sentence.endswith("with at least 1 day since previous order.")


def test_the_partition_and_order_are_those_of_the_plain_gap() -> None:
    filtered = OPERATOR.apply(ORDERS, day_gap_parameters(PER_CUSTOMER))
    unfiltered = OPERATOR.apply(ORDERS, plain_parameters(PER_CUSTOMER))
    assert filtered.sql_template.startswith(unfiltered.sql_template + "\nWHERE ")
    assert 'PARTITION BY "orders"."customer_id"' in filtered.sql_template


def test_a_complaint_gap_takes_its_own_form() -> None:
    question = "complaints more than 20 days after the previous complaint"
    windowed, values = OPERATOR.apply_with_values(
        COMPLAINTS, day_gap_parameters(question)
    )
    assert '"complaints"."created_at"' in windowed.sql_template
    assert values == {"value1": 20}


NOT_THE_FORM = [
    "orders placed more than 5 days after the previous holiday",
    "orders with time since previous order per customer more than 3 days after "
    "ordered",
    "orders placed more than 3 days after the previous complaint",
    "orders placed more than 30 days after their previous order",
    "orders more than 30 days since previous order per customer",
    "orders placed no more than 3 days after the previous order",
    "orders placed not more than 3 days after the previous order",
    "orders within 2 days of the previous order",
    "orders more than 0 days after the previous order",
    "orders more than 2.5 days after the previous order",
    "orders more than 30 days before the previous order",
    "orders with time since previous order is more than 30 days",
    "orders placed more than 30 days ago with time since the previous order",
    "order items more than 30 days after the previous order",
    "customers who ordered more than 30 days after their previous order",
]
"""Phrases that are not the form: no filter on ORDERS."""


@pytest.mark.parametrize("question", NOT_THE_FORM)
def test_any_other_phrase_adds_no_filter(question: str) -> None:
    parameters = day_gap_parameters(question)
    if DAY_GAP in parameters:
        assert not OPERATOR.applies_to(ORDERS, parameters)
        with pytest.raises(OperatorError, match="does not apply"):
            OPERATOR.rewrite(ORDERS, parameters)


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous order per customer more than 3 days after "
        "ordered",
        "orders placed more than 30 days after their previous order",
        "orders more than 30 days since previous order per customer",
        "orders placed no more than 3 days after the previous order",
        "orders within 2 days of the previous order",
        "orders more than 0 days after the previous order",
        "orders more than 2.5 days after the previous order",
        "orders more than 30 days before the previous order",
        "orders more than thirty days after the previous order",
        "orders more than -3 days after the previous order",
    ],
)
def test_without_the_form_the_plain_gap_still_applies(question: str) -> None:
    windowed, values = OPERATOR.apply_with_values(ORDERS, plain_parameters(question))
    assert "WHERE" not in windowed.sql_template
    assert values == {}
    assert windowed.candidate_id.endswith("+window:previous")


def test_previous_followed_by_a_word_that_is_no_table_refuses_only_the_day_gap() -> (
    None
):
    question = "orders placed more than 5 days after the previous holiday"
    assert not OPERATOR.applies_to(ORDERS, day_gap_parameters(question))
    assert not OPERATOR.applies_to(COMPLAINTS, day_gap_parameters(question))
    assert OPERATOR.applies_to(ORDERS, plain_parameters(question))
    assert OPERATOR.applies_to(ORDERS, day_gap_parameters(AFTER_THE))


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous for each customer",
        "orders with time since previous for every customer",
        "orders with time since previous per customer",
        "orders with time since previous, per customer",
        "orders with time since previous",
    ],
)
def test_a_connector_or_partition_after_previous_still_applies(question: str) -> None:
    windowed = OPERATOR.apply(ORDERS, plain_parameters(question))
    assert '"days_since_previous"' in windowed.sql_template


def test_previous_holiday_refuses_the_day_gap_but_not_the_plain_gap() -> None:
    question = "orders placed more than 5 days after the previous holiday"
    with_day_gap = day_gap_parameters(question)
    assert not OPERATOR.applies_to(ORDERS, with_day_gap)
    with_value = plain_parameters(question)
    with_value["value"] = with_day_gap[DAY_GAP]
    for parameters in (with_value, plain_parameters(question)):
        windowed, values = OPERATOR.apply_with_values(ORDERS, parameters)
        assert "WHERE" not in windowed.sql_template and values == {}


MAIN_PLAIN_WINDOWS = [
    ("orders with time since previous placed order", ORDERS),
    ("complaints with time since previous filed complaint", COMPLAINTS),
    ("orders with time since last purchase", ORDERS),
    ("orders with days since previous date", ORDERS),
    ("orders with time since previous purchase per customer", ORDERS),
    ("orders with time since previous shipped order", ORDERS),
    ("orders with time since previous order placed", ORDERS),
]
"""Plain windows main applies: a word after "previous" that names no table
never refuses the plain gap (review round 2)."""


@pytest.mark.parametrize(("question", "candidate"), MAIN_PLAIN_WINDOWS)
def test_a_plain_window_with_any_word_after_previous_still_applies(
    question: str, candidate: Candidate
) -> None:
    windowed, values = OPERATOR.apply_with_values(candidate, plain_parameters(question))
    assert '"days_since_previous"' in windowed.sql_template
    assert "WHERE" not in windowed.sql_template and values == {}


@pytest.mark.parametrize(
    "question",
    [
        "orders placed more than 3 days after the previous placed order",
        "orders placed more than 3 days after the previous purchase",
        "orders placed more than 3 days after the previous date",
        "complaints more than 3 days after the previous filed complaint",
    ],
)
def test_the_day_gap_needs_the_row_table_right_after_previous(question: str) -> None:
    candidate = COMPLAINTS if question.startswith("complaints") else ORDERS
    assert not OPERATOR.applies_to(candidate, day_gap_parameters(question))
    assert OPERATOR.applies_to(candidate, plain_parameters(question))


@pytest.mark.parametrize(
    "question",
    [
        "orders of customers from DE at least 2 days after their previous order "
        "per customer",
        "orders of customer Carol at least 2 days after their previous order per "
        "customer",
        "orders from UK more than 30 days after the previous order",
        "orders with total amount more than 30 days after the previous order",
    ],
)
def test_a_filter_or_another_table_beside_the_form_refuses_the_day_gap(
    question: str,
) -> None:
    assert not OPERATOR.applies_to(ORDERS, day_gap_parameters(question))


def test_previous_followed_by_another_table_does_not_filter_this_one() -> None:
    question = "complaints more than 20 days after the previous order"
    assert not OPERATOR.applies_to(COMPLAINTS, day_gap_parameters(question))
    other = "orders more than 20 days after the previous complaint"
    assert not OPERATOR.applies_to(ORDERS, day_gap_parameters(other))


def test_a_day_gap_on_a_running_total_or_a_change_does_not_apply() -> None:
    running = "orders with running total of total amount per customer"
    parameters = day_gap_parameters(AFTER_THE)
    parameters["hint"] = next(h for h in read_hints(running) if h.operator == "window")
    parameters["question"] = running
    assert not OPERATOR.applies_to(ORDERS, parameters)
    change = (
        "orders with change in total amount more than 30 days after the previous order"
    )
    assert not OPERATOR.applies_to(ORDERS, day_gap_parameters(change))


def test_the_form_must_end_at_the_hints_own_previous() -> None:
    question = (
        "orders with time since previous order, placed more than 3 days after the "
        "previous order"
    )
    parameters = day_gap_parameters(question)
    assert len(parameters["hint"].words) == 2
    assert not OPERATOR.applies_to(ORDERS, parameters)
    second = parameters["hint"].words[1]
    parameters["hint"] = dataclasses.replace(parameters["hint"], words=(second,))
    assert not OPERATOR.applies_to(ORDERS, parameters)  # "time since" is left


def test_a_candidate_with_a_where_is_still_refused() -> None:
    filtered = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + '\nWHERE "orders"."id" > 1'
    )
    assert not OPERATOR.applies_to(filtered, day_gap_parameters(AFTER_THE))


def test_a_day_gap_that_is_not_a_value_raises() -> None:
    parameters = plain_parameters(AFTER_THE)
    parameters[DAY_GAP] = 30
    with pytest.raises(OperatorError, match="'day_gap' must be a Value"):
        OPERATOR.applies_to(ORDERS, parameters)


def test_value_and_day_gap_together_raise() -> None:
    parameters = day_gap_parameters(AFTER_THE)
    parameters["value"] = parameters[DAY_GAP]
    with pytest.raises(OperatorError, match="not both"):
        OPERATOR.applies_to(ORDERS, parameters)


def test_no_hint_means_no_window_even_with_a_day_gap() -> None:
    parameters = day_gap_parameters(AFTER_THE)
    del parameters["hint"]
    assert not OPERATOR.applies_to(ORDERS, parameters)
