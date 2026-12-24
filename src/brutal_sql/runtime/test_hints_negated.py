"""ANT-126: "no more than N" is "<=" N and "no less than N" is ">=" N."""

import pytest

from brutal_sql.runtime import read_hints
from brutal_sql.runtime.test_hints import found, where


@pytest.mark.parametrize(
    "phrase", ["no more than", "not more than", "no greater than", "not greater than"]
)
def test_a_negated_more_than_is_at_most(phrase: str) -> None:
    question = f"customers with {phrase} 5 orders"
    assert found(question) == where("<=")
    assert read_hints(question)[0].matched_text == (phrase,)
    assert read_hints(question)[0].rule == "no_more_than"


@pytest.mark.parametrize(
    "phrase", ["no less than", "not less than", "no fewer than", "not fewer than"]
)
def test_a_negated_less_than_is_at_least(phrase: str) -> None:
    question = f"order items with quantity {phrase} 5"
    assert found(question) == where(">=")
    assert read_hints(question)[0].rule == "no_less_than"


def test_the_negated_phrase_keeps_its_case_in_the_matched_words() -> None:
    hint = read_hints("No More Than 5 orders")[0]
    assert (hint.operator, hint.matched_text) == ("where", ("No More Than",))


@pytest.mark.parametrize(
    ("question", "comparison"),
    [
        ("more than 5 orders", ">"),
        ("less than 5 orders", "<"),
        ("fewer than 5 orders", "<"),
        ("nobody with more than 5 orders", ">"),
        ("notes with more than 5 orders", ">"),
        ("not much more than 5 orders", ">"),
        ("never more than 5 orders", ">"),
    ],
)
def test_near_misses_keep_their_own_comparison(question: str, comparison: str) -> None:
    """Only "no" / "not" right before the phrase negates it in a hint; a
    negation further back is left to value_comparisons, which refuses it."""
    assert found(question) == where(comparison)


def test_any_spaces_inside_the_negated_phrase_still_negate_it() -> None:
    assert found("not  more than 5 orders") == where("<=")
    assert found("no\tless than 5 orders") == where(">=")
