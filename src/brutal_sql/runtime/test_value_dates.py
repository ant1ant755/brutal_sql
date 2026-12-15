"""Tests for finding the dates of a question (ANT-95)."""

from datetime import date

import pytest

from brutal_sql.runtime import DateRange, ValueKind, find_dates


def ranges(question: str) -> list[tuple[date, date]]:
    """Return each date found as (start, end)."""
    return [(value.value.start, value.value.end) for value in find_dates(question)]


def test_an_iso_date_is_a_one_day_range() -> None:
    [value] = find_dates("orders on 2024-03-01")
    assert value.kind is ValueKind.DATE
    assert value.value == DateRange(date(2024, 3, 1), date(2024, 3, 2))
    assert value.words.text == "2024-03-01"


def test_an_iso_date_at_a_year_end_ends_next_year() -> None:
    assert ranges("2023-12-31") == [(date(2023, 12, 31), date(2024, 1, 1))]


def test_a_leap_day_is_a_date() -> None:
    assert ranges("on 2024-02-29") == [(date(2024, 2, 29), date(2024, 3, 1))]


@pytest.mark.parametrize(
    "question",
    ["on 2024-13-45", "on 2024-02-30", "on 2023-02-29", "on 2024-00-10", "x2024-03-01"],
)
def test_an_iso_date_that_is_no_real_day_is_not_a_date(question: str) -> None:
    assert find_dates(question) == []


@pytest.mark.parametrize(
    "question, start, end",
    [
        ("after March 2024", date(2024, 3, 1), date(2024, 4, 1)),
        ("in december 2023", date(2023, 12, 1), date(2024, 1, 1)),
        ("FEBRUARY   2024", date(2024, 2, 1), date(2024, 3, 1)),
    ],
)
def test_month_and_year_is_a_month_range(question: str, start: date, end: date) -> None:
    assert ranges(question) == [(start, end)]


@pytest.mark.parametrize(
    "question",
    ["after March", "March 24", "Marching 2024", "March 2024x", "Mar 2024"],
)
def test_a_month_without_a_full_year_is_not_a_date(question: str) -> None:
    assert find_dates(question) == []


@pytest.mark.parametrize(
    "question", ["in 2023", "during 2023", "after 2023", "before 2023", "since 2023"]
)
def test_a_year_after_a_date_word_is_a_year_range(question: str) -> None:
    assert ranges(question) == [(date(2023, 1, 1), date(2024, 1, 1))]


@pytest.mark.parametrize(
    "question",
    ["more than 2023 orders", "2023 orders", "in 1800", "in 2023rd", "in 3023"],
)
def test_a_year_without_a_date_word_is_not_a_date(question: str) -> None:
    assert find_dates(question) == []


def test_between_two_years_gives_both_years() -> None:
    assert ranges("between 2020 and 2023") == [
        (date(2020, 1, 1), date(2021, 1, 1)),
        (date(2023, 1, 1), date(2024, 1, 1)),
    ]


def test_a_second_year_needs_a_first_year_date() -> None:
    assert find_dates("more than 2020 and 2023") == []


def test_month_and_year_is_not_also_a_year() -> None:
    assert len(find_dates("in March 2024")) == 1


def test_dates_are_ordered_by_position() -> None:
    found = find_dates("since 2020, March 2021 and 2022-05-01")
    assert [value.words.text for value in found] == [
        "2020",
        "March 2021",
        "2022-05-01",
    ]


def test_no_date_gives_an_empty_list() -> None:
    assert find_dates("orders with more than 3 items") == []
    assert find_dates("") == []


@pytest.mark.parametrize(
    "question, second",
    [
        ("between March 2024 and 2025", (date(2025, 1, 1), date(2026, 1, 1))),
        ("between 2024-01-01 and 2025", (date(2025, 1, 1), date(2026, 1, 1))),
        ("from March 2024 to 2025", (date(2025, 1, 1), date(2026, 1, 1))),
    ],
)
def test_a_year_after_any_date_and_and_or_to_is_a_date(
    question: str, second: tuple[date, date]
) -> None:
    found = ranges(question)
    assert len(found) == 2 and found[1] == second


@pytest.mark.parametrize(
    "question", ["March 2024 or 2025", "March 2024 and then 2025", "March 2024, 2025"]
)
def test_a_year_after_a_date_without_and_or_to_is_not_a_date(question: str) -> None:
    assert len(find_dates(question)) == 1


@pytest.mark.parametrize(
    "question", ["since 2024/03/01", "on 2024-03-01T10:00", "in 2024:05", "in 1,2024"]
)
def test_dates_joined_to_digits_by_slash_colon_or_comma_are_not_read(
    question: str,
) -> None:
    assert find_dates(question) == []
