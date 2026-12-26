"""Tests for reading the day-gap form and its value slot (ANT-122)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from brutal_sql.graph import TableColumn, ValueType
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.test_window import shop_graph
from brutal_sql.runtime.operators.window_day_gap import (
    day_gap_form,
    day_gap_slot,
    has_only_form_words,
    is_whole_day_count,
)
from brutal_sql.runtime.operators.window_words import content_word_follows
from brutal_sql.runtime.value_model import DateRange, Value, ValueKind

GRAPH = shop_graph()


def first_value(question: str) -> Value:
    """Return the question's first extracted value."""
    return extract_values(question, GRAPH)[0]


def window_hint(question: str) -> Hint:
    """Return the question's window hint."""
    return next(h for h in read_hints(question) if h.operator == "window")


@pytest.mark.parametrize(
    ("question", "their"),
    [
        ("orders placed more than 30 days after the previous order", False),
        ("orders less than 4 days since the previous order", False),
        ("orders at least 2 days after their previous order per customer", True),
        ("orders at most 9 days since their previous orders per customer", True),
        ("orders at least 1 day since the previous order", False),
        ("orders placed MORE THAN 30 DAYS AFTER THE PREVIOUS ORDER", False),
    ],
)
def test_the_form_is_read_with_its_words(question: str, their: bool) -> None:
    value = first_value(question)
    form = day_gap_form(question, value)
    assert form is not None
    assert form.value == value
    assert form.their is their
    assert form.kind.text.lower() == "previous"
    assert question[form.kind.start : form.kind.end] == form.kind.text
    comparison, number, joint = form.words
    assert (comparison, number) == (value.comparison_words, value.words)
    assert question[joint.start : joint.end] == joint.text
    assert joint.text.lower().startswith("day")
    assert joint.text.lower().split()[-1] in ("the", "their")


@pytest.mark.parametrize(
    "question",
    [
        "orders with more than 30 days since previous order per customer",
        "orders placed no more than 3 days after the previous order",
        "orders placed not more than 3 days after the previous order",
        "orders more than 30 days before the previous order",
        "orders placed more than 30 days after the customer's previous order",
        "orders placed more than 30 days ago and time since the previous order",
        "orders more than 30 weeks after the previous order",
        "orders more than 30 days after a previous order",
        "orders more than 30 days after the previously placed order",
        "orders with time since previous order is more than 30 days",
        "orders with time since previous order per customer, shipped more than 3 "
        "days after ordered",
    ],
)
def test_any_other_phrase_is_not_the_form(question: str) -> None:
    assert all(
        day_gap_form(question, v) is None for v in extract_values(question, GRAPH)
    )


def test_a_number_without_comparison_words_or_not_a_number_is_not_the_form() -> None:
    question = "orders within 2 days of the previous order"
    assert day_gap_form(question, first_value(question)) is None
    words = MatchedWords("30", 17, 19)
    day = date(2026, 1, 1)
    dates = Value(ValueKind.DATE, DateRange(day, day + timedelta(days=1)), words)
    assert (
        day_gap_form("orders more than 30 days after the previous order", dates) is None
    )


def test_words_between_the_comparison_and_the_number_break_the_form() -> None:
    question = "orders more than 30 days after the previous order"
    value = first_value(question)
    moved = Value(
        value.kind,
        value.value,
        value.words,
        comparison=value.comparison,
        comparison_words=MatchedWords("orders", 0, 6),
    )
    assert day_gap_form(question, moved) is None
    other = Value(
        value.kind,
        value.value,
        value.words,
        comparison="<",
        comparison_words=value.comparison_words,
    )
    assert day_gap_form(question, other) is None


@pytest.mark.parametrize(("number", "whole"), [(30, True), (1, True)])
def test_a_whole_number_above_zero_is_a_day_count(number: int, whole: bool) -> None:
    value = Value(ValueKind.NUMBER, number, MatchedWords(str(number), 0, 2))
    assert is_whole_day_count(value) is whole


@pytest.mark.parametrize("number", [0, -3, Decimal("2.5"), Decimal("3")])
def test_zero_negative_and_decimal_numbers_are_not_day_counts(
    number: object,
) -> None:
    value = Value(ValueKind.NUMBER, number, MatchedWords(str(number), 0, 2))
    assert not is_whole_day_count(value)


def test_zero_and_a_fraction_still_read_as_the_form_but_not_as_day_counts() -> None:
    for question in (
        "orders more than 0 days after the previous order",
        "orders more than 2.5 days after the previous order",
    ):
        form = day_gap_form(question, first_value(question))
        assert form is not None and not is_whole_day_count(form.value)


def test_a_negative_or_spelled_out_number_gives_no_value_to_read() -> None:
    assert (
        extract_values("orders more than -3 days after the previous order", GRAPH) == []
    )
    assert (
        extract_values("orders more than thirty days after the previous order", GRAPH)
        == []
    )


def test_the_day_gap_slot_is_on_the_gap_with_one_comparison() -> None:
    slot = day_gap_slot(3, ">=")
    assert slot.slot_id == "value3"
    assert slot.column == TableColumn("windowed", "days_since_previous")
    assert slot.value_type is ValueType.NUMBER
    assert slot.operators == (">=",)


@pytest.mark.parametrize("comparison", ["=", "!=", "> 1; --", None, 5])
def test_the_day_gap_slot_refuses_other_comparisons(comparison: object) -> None:
    with pytest.raises(OperatorError, match="comparison must be one of"):
        day_gap_slot(1, comparison)  # type: ignore[arg-type]


def only_form_words(question: str, table: str) -> bool:
    """Return has_only_form_words for the question's first value's form."""
    form = day_gap_form(question, first_value(question))
    assert form is not None
    return has_only_form_words(question, window_hint(question), form, table)


@pytest.mark.parametrize(
    ("question", "table"),
    [
        ("orders placed more than 3 days after the previous order", "orders"),
        ("show all orders with at least 3 days since the previous order", "orders"),
        ("complaints more than 3 days after the previous complaint", "complaints"),
        ("orders more than 3 days after their previous order per customer", "orders"),
        (
            "orders more than 3 days after their previous order for each customer",
            "orders",
        ),
        ("order items more than 3 days after the previous order item", "order_items"),
    ],
)
def test_only_the_form_the_hint_and_the_row_table_is_left(
    question: str, table: str
) -> None:
    assert only_form_words(question, table)


@pytest.mark.parametrize(
    ("question", "table"),
    [
        ("orders placed more than 3 days after the previous complaint", "complaints"),
        (
            "orders of customers from DE at least 2 days after their previous order "
            "per customer",
            "orders",
        ),
        (
            "orders of customer Carol at least 2 days after their previous order per "
            "customer",
            "orders",
        ),
        ("orders from UK more than 3 days after the previous order", "orders"),
        ("order items more than 3 days after the previous order item", "orders"),
        (
            "orders with total amount more than 3 days after the previous order",
            "orders",
        ),
        (
            "customers who ordered more than 30 days after their previous order",
            "orders",
        ),
    ],
)
def test_another_table_a_filter_or_a_measure_is_left_over(
    question: str, table: str
) -> None:
    assert not only_form_words(question, table)


@pytest.mark.parametrize(
    ("question", "follows"),
    [
        ("previous holiday", True),
        ("previous Order", True),
        ("previous purchase per customer", True),
        ("previous", False),
        ("previous, per customer", False),
        ("previous 3 orders", False),
        ("previous for each customer", False),
        ("previous and total amount", False),
        ("previous per customer", False),
    ],
)
def test_content_word_follows_skips_connectors(question: str, follows: bool) -> None:
    assert content_word_follows(question, len("previous")) is follows
