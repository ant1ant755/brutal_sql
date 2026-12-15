"""Tests for finding the numbers of a question (ANT-95)."""

from decimal import Decimal

import pytest

from brutal_sql.runtime import ValueKind, find_numbers


def numbers(question: str) -> list[object]:
    """Return the numbers found in the question."""
    return [value.value for value in find_numbers(question)]


@pytest.mark.parametrize(
    "question, expected",
    [
        ("more than 3 orders", [3]),
        ("at least 120 items", [120]),
        ("orders 3, 7 and 12.", [3, 7, 12]),
        ("costs $100", [100]),
        ("between 10 and 20", [10, 20]),
    ],
)
def test_digits_are_numbers(question: str, expected: list[int]) -> None:
    assert numbers(question) == expected


@pytest.mark.parametrize(
    "question",
    ["the 3rd order", "the 1st customer", "sales in Q3", "release v2", "2nd place"],
)
def test_digits_inside_a_word_are_not_numbers(question: str) -> None:
    assert numbers(question) == []


def test_a_decimal_is_a_decimal_not_a_float() -> None:
    found = find_numbers("rating above 4.5")
    assert [value.value for value in found] == [Decimal("4.5")]
    assert isinstance(found[0].value, Decimal)


@pytest.mark.parametrize("question", ["version 1.2.3", "item 10-20", "2024-13-45"])
def test_dotted_or_hyphenated_digits_are_not_numbers(question: str) -> None:
    assert numbers(question) == []


@pytest.mark.parametrize(
    "question, expected",
    [
        ("more than three orders", [3]),
        ("at least Twelve items", [12]),
        ("one or twenty", [1, 20]),
        ("ELEVEN", [11]),
    ],
)
def test_number_words_one_to_twenty_are_numbers(
    question: str, expected: list[int]
) -> None:
    assert numbers(question) == expected


@pytest.mark.parametrize(
    "question",
    ["someone ordered", "the third order", "twenty-one items", "thirty items", "tens"],
)
def test_other_words_are_not_numbers(question: str) -> None:
    assert numbers(question) == []


def test_a_number_keeps_its_words_and_position() -> None:
    question = "more than 3 orders"
    [value] = find_numbers(question)
    assert value.kind is ValueKind.NUMBER
    assert question[value.words.start : value.words.end] == value.words.text == "3"
    assert value.comparison is None and value.columns == ()


def test_numbers_are_ordered_by_position() -> None:
    assert numbers("five then 2 then one") == [5, 2, 1]


def test_no_number_gives_an_empty_list() -> None:
    assert find_numbers("orders with status pending") == []
    assert find_numbers("") == []


@pytest.mark.parametrize(
    "question",
    [
        "more than 1,000 orders",
        "after 3:30",
        "since 2024/03/01",
        "after 2024-03-01T10:00",
        "ratio 3/4",
    ],
)
def test_digits_joined_by_comma_colon_or_slash_are_not_read(question: str) -> None:
    assert numbers(question) == []


@pytest.mark.parametrize(
    "question, expected",
    [("orders 3, 4 and 5", [3, 4, 5]), ("at 3: then 4/", [3, 4]), ("x,3", [3])],
)
def test_a_comma_colon_or_slash_without_a_digit_keeps_the_number(
    question: str, expected: list[int]
) -> None:
    assert numbers(question) == expected


def test_only_ascii_digits_are_numbers() -> None:
    assert numbers("more than ১২ orders") == []
