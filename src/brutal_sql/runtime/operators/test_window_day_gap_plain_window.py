"""Tests that the day-gap filter (ANT-122) leaves the plain window as on
main: a word after "previous" that names no table refuses only the day gap
(review round 2)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.test_window import OPERATOR, ORDERS
from brutal_sql.runtime.operators.test_window_day_gap_operator import (
    AFTER_THE,
    COMPLAINTS,
    day_gap_parameters,
    plain_parameters,
)
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP


def test_previous_followed_by_a_word_that_is_no_table_refuses_only_the_day_gap() -> (
    None
):
    question = "orders placed more than 5 days after the previous holiday"
    assert not OPERATOR.applies_to(ORDERS, day_gap_parameters(question))
    assert not OPERATOR.applies_to(COMPLAINTS, day_gap_parameters(question))
    assert OPERATOR.applies_to(ORDERS, plain_parameters(question))
    assert OPERATOR.applies_to(ORDERS, day_gap_parameters(AFTER_THE))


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
