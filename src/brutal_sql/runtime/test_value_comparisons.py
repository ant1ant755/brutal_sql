"""Tests for pairing values with comparison words (ANT-95)."""

import pytest

from brutal_sql.runtime import (
    Hint,
    MatchedWords,
    find_numbers,
    pair_comparisons,
    read_hints,
)
from brutal_sql.runtime.value_comparisons import where_comparisons


def paired(question: str) -> list[tuple[object, str | None]]:
    """Return each number of the question with its comparison."""
    values = pair_comparisons(question, find_numbers(question), read_hints(question))
    return [(value.value, value.comparison) for value in values]


@pytest.mark.parametrize(
    "question, comparison",
    [
        ("more than 3 orders", ">"),
        ("greater than 3", ">"),
        ("at least 3", ">="),
        ("greater than or equal to 3", ">="),
        ("less than 3", "<"),
        ("fewer than three", "<"),
        ("at most 3", "<="),
        ("equal to 3", "="),
        ("spent more than $3", ">"),
    ],
)
def test_a_comparison_pairs_with_the_value_after_it(
    question: str, comparison: str
) -> None:
    assert paired(question) == [(3, comparison)]


def test_the_comparison_words_are_kept() -> None:
    question = "customers with more than 3 orders"
    [value] = pair_comparisons(question, find_numbers(question), read_hints(question))
    assert value.comparison_words == MatchedWords("more than", 15, 24)


def test_between_gives_at_least_and_at_most() -> None:
    assert paired("between 10 and 20") == [(10, ">="), (20, "<=")]


def test_between_without_a_second_value_pairs_nothing() -> None:
    assert paired("between 10 or so") == [(10, None)]


def test_between_needs_and_between_the_values() -> None:
    assert paired("between 10, 20") == [(10, None), (20, None)]


def test_more_than_3rd_pairs_nothing() -> None:
    assert paired("more than 3rd") == []


def test_a_comparison_far_from_the_value_pairs_nothing() -> None:
    assert paired("more than the 3 orders") == [(3, None)]


def test_a_comparison_pairs_with_only_the_first_value() -> None:
    assert paired("more than 3 and 5") == [(3, ">"), (5, None)]


def test_each_value_gets_its_nearest_comparison() -> None:
    assert paired("at least 2 items and less than 50") == [(2, ">="), (50, "<")]


def test_a_value_without_comparison_words_has_none() -> None:
    assert paired("3 orders") == [(3, None)]


def test_only_where_hints_give_comparisons() -> None:
    hints = read_hints("top 3 by total")
    assert where_comparisons(hints) == []


def test_a_where_hint_with_an_unknown_comparison_is_ignored() -> None:
    words = MatchedWords("more than", 0, 9)
    hint = Hint("where", {"comparison": "LIKE"}, (words,), "made_up")
    assert where_comparisons([hint]) == []


def test_no_values_gives_an_empty_list() -> None:
    assert pair_comparisons("more than", [], read_hints("more than")) == []


def test_between_pairs_only_the_first_two_values() -> None:
    assert paired("between 5 and 10 and 20") == [(5, ">="), (10, "<="), (20, None)]
