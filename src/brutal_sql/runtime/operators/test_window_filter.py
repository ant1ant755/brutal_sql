"""Tests for when a number filters the window value (ANT-103, review 1)."""

from datetime import date, timedelta

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import is_window_filter
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.test_window import OPERATOR, ORDERS, shop_graph
from brutal_sql.runtime.operators.test_window_words import AMOUNT, ORDERED_AT
from brutal_sql.runtime.operators.window_filter import (
    follows_window_words,
    is_day_count,
)
from brutal_sql.runtime.value_model import DateRange, Value, ValueKind

GRAPH = shop_graph()
RUNNING = "orders with running total of total amount per customer"
CHANGE = "orders with change in total amount since previous order per customer"


def fits(question: str, target: OutputItem = AMOUNT) -> bool:
    """Return is_window_filter for the question's first value and window hint."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    value = extract_values(question, GRAPH)[0]
    return is_window_filter(GRAPH, question, value, hint, target)


def applies(question: str) -> bool:
    """Return True if the operator applies to ORDERS with the question's value."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    value = extract_values(question, GRAPH)[0]
    parameters = {"hint": hint, "question": question, "value": value}
    return OPERATOR.applies_to(ORDERS, parameters)


@pytest.mark.parametrize(
    "question",
    [
        f"{RUNNING} is more than 10",
        f"{RUNNING} more than 10",
        "orders whose running total of total amount per customer is at most 9",
        f"{CHANGE} of more than 5",
        f"{CHANGE} is less than 2",
    ],
)
def test_a_comparison_right_after_the_window_words_filters_it(question: str) -> None:
    assert fits(question)
    assert applies(question)


@pytest.mark.parametrize(
    "question",
    [
        f"{RUNNING} and total amount more than 5",
        f"{RUNNING} where total amount is more than 5",
        f"{RUNNING}, with total amount more than 5",
        f"{RUNNING} and quantity more than 5",
        f"orders with total amount more than 5 and {RUNNING[12:]}",
        f"{CHANGE} and total amount more than 5",
        f"{CHANGE} where total amount is at least 5",
        f"{RUNNING} is more than 10 days",
    ],
)
def test_a_comparison_on_the_rows_own_measure_is_not_a_window_filter(
    question: str,
) -> None:
    assert not fits(question)
    assert not applies(question)


@pytest.mark.parametrize(
    "question",
    [
        "orders placed more than 30 days ago with time since previous order",
        "orders with time since previous order more than 30",
        "orders with time since previous order and total amount more than 30",
        "orders with time since previous order per customer, shipped more than 3 "
        "days after ordered",
        "orders with time since previous order per customer and more than 30 days "
        "since signup",
        "orders with more than 20 days from ordered to delivered and time since "
        "previous order",
        "orders with more than 30 days since signup and time since previous order",
    ],
)
def test_a_number_beside_a_date_gap_is_not_a_filter(question: str) -> None:
    assert not fits(question, ORDERED_AT)


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous order more than 30",
        "orders with time since previous order and total amount more than 30",
    ],
)
def test_a_number_not_in_days_beside_a_date_gap_does_not_apply(question: str) -> None:
    assert not applies(question)


def test_a_value_without_a_comparison_or_not_a_number_is_not_a_filter() -> None:
    question = f"{RUNNING} more than 10"
    hint = next(h for h in read_hints(question) if h.operator == "window")
    words = MatchedWords("10", len(question) - 2, len(question))
    bare = Value(ValueKind.NUMBER, 10, words)
    assert not is_window_filter(GRAPH, question, bare, hint, AMOUNT)
    day = date(2026, 1, 1)
    dates = Value(ValueKind.DATE, DateRange(day, day + timedelta(days=1)), words)
    assert not is_window_filter(GRAPH, question, dates, hint, AMOUNT)


def test_follows_window_words_needs_the_comparison_after_them() -> None:
    question = f"{RUNNING} is more than 10"
    hint = next(h for h in read_hints(question) if h.operator == "window")
    start = question.index("more than")
    assert follows_window_words(GRAPH, question, hint, AMOUNT, start)
    assert not follows_window_words(GRAPH, question, hint, AMOUNT, 3)
    late = f"{RUNNING} and then is more than 10"
    late_hint = next(h for h in read_hints(late) if h.operator == "window")
    late_start = late.index("more than")
    assert not follows_window_words(GRAPH, late, late_hint, AMOUNT, late_start)


DAY_GAP_QUESTIONS = [
    "orders with more than 30 days since previous order per customer",
    "orders placed more than 30 days after their previous order",
    "orders placed more than 5 days after the previous holiday",
    "orders with time since previous order per customer more than 3 days after "
    "ordered",
    "orders with time since previous order is more than 30 days",
]
"""Questions with "N days": the day-gap filter is not built (ANT-122)."""


def plain_gap(question: str, with_value: bool) -> tuple[Candidate, dict] | None:
    """Return the window on ORDERS and its bound values, None if it does not
    apply; with_value passes the question's number as "value"."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    parameters: dict = {"hint": hint, "question": question}
    if with_value:
        parameters["value"] = extract_values(question, GRAPH)[0]
    if not OPERATOR.applies_to(ORDERS, parameters):
        return None
    return OPERATOR.apply_with_values(ORDERS, parameters)


@pytest.mark.parametrize("question", DAY_GAP_QUESTIONS)
@pytest.mark.parametrize("with_value", [True, False])
def test_n_days_adds_no_filter_and_no_bound_value(
    question: str, with_value: bool
) -> None:
    assert not fits(question, ORDERED_AT)
    applied = plain_gap(question, with_value)
    if "holiday" not in question:  # which table "previous holiday" names: ANT-122
        assert applied is not None
    if applied is None:
        return
    windowed, values = applied
    assert "WHERE" not in windowed.sql_template
    assert values == {}
    assert windowed.value_slots == ORDERS.value_slots
    assert windowed.candidate_id.endswith("+window:previous")


def test_n_days_with_or_without_a_value_gives_the_same_plain_gap() -> None:
    question = DAY_GAP_QUESTIONS[0]
    with_value, without_value = plain_gap(question, True), plain_gap(question, False)
    assert with_value[0].sql_template == without_value[0].sql_template
    assert with_value[0].sentence == without_value[0].sentence


def test_is_day_count_needs_a_number_followed_by_days() -> None:
    question = "orders with more than 30 days since previous order"
    assert is_day_count(question, extract_values(question, GRAPH)[0])
    plain_number = f"{RUNNING} is more than 10"
    assert not is_day_count(plain_number, extract_values(plain_number, GRAPH)[0])
    words = MatchedWords("30", question.index("30"), question.index("30") + 2)
    day = date(2026, 1, 1)
    dates = Value(ValueKind.DATE, DateRange(day, day + timedelta(days=1)), words)
    assert not is_day_count(question, dates)
