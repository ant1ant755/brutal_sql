"""ANT-126: a negation further back makes a comparison unclear; "no more
than" is "<="; a year after a bare word ("over 2024") is no amount."""

from datetime import date

import pytest

from brutal_sql.runtime import extract_values
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.test_where import FULL_ORDERS, shop_graph
from brutal_sql.runtime.value_comparisons import (
    governs_what_follows,
    is_bare_year,
    is_unclear_comparison,
    plain_comparisons,
)
from brutal_sql.runtime.value_model import DateRange, Value, ValueKind
from brutal_sql.runtime.values import plain_question


def first_value(question: str) -> Value:
    """Return the first value of the question on the shop graph."""
    return extract_values(question, shop_graph())[0]


@pytest.mark.parametrize(
    "question",
    [
        "orders that are not in any way over 7",
        "orders with total amount not at all much over 7",
        "orders that aren't, for any customer, more than 7",
        "orders not after March 2024",
        "orders that never had a total amount of at least 7",
        "orders with total amount never more than 7",
        "orders not placed after January 2026",
        "orders without any doubt more than 7",
    ],
)
def test_a_negation_before_the_comparison_words_is_unclear(question: str) -> None:
    assert is_unclear_comparison(question, first_value(question))
    assert plain_question(question, shop_graph())[1]


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount not much over 7",
        "orders with total amount isn't really under 7",
    ],
)
def test_a_negation_a_word_or_two_before_a_bare_word_is_still_unclear(
    question: str,
) -> None:
    assert is_unclear_comparison(question, first_value(question))


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount over 7",
        "orders with total amount not over 7",
        "orders with total amount isn't under 7",
        "orders with total amount no more than 7",
        "orders with total amount not less than 7",
        "orders with total amount 7",
        "orders with no complaints in January 2026",
        "total amount not 7",
        "notable orders with total amount over 7",
        "orders with a note and total amount more than 7",
        "orders with no complaints and total amount more than 7",
        "orders that have no complaints with total amount more than 7",
        "orders with no complaints with total amount at least 7",
        "orders with no complaints placed after January 2026",
        "products never ordered with unit price more than 2",
        "orders without complaints and total amount more than 7",
        "customers with no complaints and more than 1 orders",
        "orders with total amount at least 7 that have no complaints",
    ],
)
def test_a_clear_comparison_or_no_comparison_is_not_unclear(question: str) -> None:
    assert not is_unclear_comparison(question, first_value(question))


@pytest.mark.parametrize(
    ("question", "comparison", "words"),
    [
        ("orders with total amount no more than 7", "<=", "no more than"),
        ("orders with total amount not more than 7", "<=", "not more than"),
        ("orders with total amount not  more than 7", "<=", "not  more than"),
        ("orders with total amount no greater than 7", "<=", "no greater than"),
        ("orders with total amount no less than 7", ">=", "no less than"),
        ("orders with total amount not less than 7", ">=", "not less than"),
        ("orders with total amount no fewer than 7", ">=", "no fewer than"),
        ("orders with total amount not fewer than 7", ">=", "not fewer than"),
    ],
)
def test_no_more_than_pairs_at_most_and_no_less_than_at_least(
    question: str, comparison: str, words: str
) -> None:
    value = first_value(question)
    assert (value.value, value.comparison) == (7, comparison)
    assert value.comparison_words is not None
    assert value.comparison_words.text == words


def test_where_binds_no_more_than_as_at_most() -> None:
    question = "orders with total amount no more than 7"
    parameters = {"value": first_value(question), "question": question}
    filtered, values = WhereOperator(shop_graph()).apply_with_values(
        FULL_ORDERS, parameters
    )
    assert filtered.value_slots[-1].operators == ("<=",)
    assert values == {"value1": 7}


def test_where_filters_nothing_on_an_unclear_comparison() -> None:
    question = "orders not after March 2024"
    parameters = {"value": first_value(question), "question": question}
    assert not WhereOperator(shop_graph()).applies_to(FULL_ORDERS, parameters)


@pytest.mark.parametrize(
    "question", ["orders over 2024", "orders above 1900", "orders below 2099"]
)
def test_a_whole_number_year_after_a_bare_word_is_a_bare_year(question: str) -> None:
    assert is_bare_year(first_value(question))


@pytest.mark.parametrize(
    "question",
    [
        "orders over 100",
        "orders over 2100",
        "orders over 1899",
        "orders more than 2024",
        "orders over 2024.50",
        "orders in 2024",
        "orders 2024",
    ],
)
def test_other_numbers_and_dates_are_no_bare_year(question: str) -> None:
    assert not is_bare_year(first_value(question))


def test_a_date_value_is_no_bare_year() -> None:
    words = MatchedWords("2024", 12, 16)
    year = DateRange(date(2024, 1, 1), date(2025, 1, 1))
    date_value = Value(
        ValueKind.DATE, year, words, (), ">", MatchedWords("over", 7, 11)
    )
    assert not is_bare_year(date_value)


def test_plain_comparisons_keeps_a_bare_year_as_it_is() -> None:
    question = "orders with total amount over 2024"
    values = extract_values(question, shop_graph())
    assert plain_comparisons(question, values) == question
    assert plain_question(question, shop_graph()) == (question, False)


@pytest.mark.parametrize(
    "text",
    [
        "orders that are not in any way ",
        "orders not ",
        "orders not placed ",
        "orders that never had a total amount of ",
        "orders that aren't, for any customer, ",
        "orders without any doubt ",
        "no complaints and orders not ",
    ],
)
def test_a_negation_with_no_boundary_after_its_word_governs(text: str) -> None:
    assert governs_what_follows(text)


@pytest.mark.parametrize(
    "text",
    [
        "orders with no complaints and total amount ",
        "orders that have no complaints with total amount ",
        "orders with no complaints placed ",
        "products never ordered with unit price ",
        "orders without complaints that have total amount ",
        "orders with total amount ",
        "notable orders with total amount ",
        "",
    ],
)
def test_an_anti_join_phrase_or_no_negation_does_not_govern(text: str) -> None:
    assert not governs_what_follows(text)
