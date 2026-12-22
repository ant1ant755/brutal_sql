"""ANT-123: "over", "above", "under" and "below" compare the value after them."""

from decimal import Decimal

import pytest

from brutal_sql.runtime import OperatorError, extract_values
from brutal_sql.runtime.operators.test_where import shop_graph
from brutal_sql.runtime.value_comparisons import (
    has_unclear_negation,
    pair_bare_comparison,
    plain_comparisons,
)
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.runtime.values import plain_question


def comparisons(question: str) -> list[tuple[object, str | None, str | None]]:
    """Return (value, comparison, comparison words) of each value."""
    return [
        (
            value.value,
            value.comparison,
            value.comparison_words.text if value.comparison_words else None,
        )
        for value in extract_values(question, shop_graph())
    ]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("orders with total amount over 10", [(10, ">", "over")]),
        ("orders with total amount above 10", [(10, ">", "above")]),
        ("orders with total amount under 10", [(10, "<", "under")]),
        ("orders with total amount below 10", [(10, "<", "below")]),
        ("orders with total amount Over $10", [(10, ">", "Over")]),
        ("total amount below 7.50", [(Decimal("7.50"), "<", "below")]),
    ],
)
def test_bare_comparison_words_pair_the_value_after_them(
    question: str, expected: list[tuple[object, str, str]]
) -> None:
    assert comparisons(question) == expected


def test_over_and_above_read_like_more_than() -> None:
    (more,) = extract_values("total amount more than 10", shop_graph())
    for word in ("over", "above"):
        (value,) = extract_values(f"total amount {word} 10", shop_graph())
        assert (value.value, value.comparison) == (more.value, more.comparison)


def test_a_bare_word_never_pairs_a_date() -> None:
    (value,) = extract_values("orders over March 2024", shop_graph())
    assert value.kind is ValueKind.DATE and value.comparison is None
    assert pair_bare_comparison("orders over March 2024", value) is value


@pytest.mark.parametrize(
    "question",
    [
        "employees under manager 2",
        "orders over the past 30 days",
        "turnover 10",
        "overall 10",
        "underpaid 10",
        "orders above average 10",
    ],
)
def test_near_misses_leave_the_value_unpaired(question: str) -> None:
    assert [comparison for _, comparison, _ in comparisons(question)] == [None]


def test_a_value_with_a_comparison_keeps_it() -> None:
    (paired,) = extract_values("total amount at least 10", shop_graph())
    question = "total amount at least 10 over"
    assert pair_bare_comparison(question, paired) is paired
    assert paired.comparison == ">="


def test_a_bare_word_pairs_only_the_first_value_after_it() -> None:
    assert comparisons("total amount over 10 and discount 2") == [
        (10, ">", "over"),
        (2, None, None),
    ]


def test_pair_bare_comparison_never_pairs_an_enum_label() -> None:
    (label,) = extract_values("orders over pending", shop_graph())
    assert label.kind is ValueKind.ENUM
    assert pair_bare_comparison("orders over pending", label).comparison is None


def test_pair_bare_comparison_returns_a_value_without_a_word_unchanged() -> None:
    words = extract_values("orders 3", shop_graph())[0].words
    value = Value(ValueKind.NUMBER, 3, words)
    assert pair_bare_comparison("orders 3", value) is value


@pytest.mark.parametrize(
    ("question", "comparison"),
    [
        ("orders with total amount not over 7", "<="),
        ("orders with total amount not  over 7", "<="),
        ("orders with total amount isn't over 7", "<="),
        ("orders with total amount isn\u2019t above 7", "<="),
        ("orders with total amount never over 7", "<="),
        ("orders with total amount not under 7", ">="),
        ("orders with total amount never below 7", ">="),
    ],
)
def test_a_negation_right_before_turns_the_comparison_around(
    question: str, comparison: str
) -> None:
    (value,) = extract_values(question, shop_graph())
    assert value.comparison == comparison
    assert not has_unclear_negation(question, value)


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount not much over 7",
        "orders with total amount isn't really over 7",
        "orders with total amount never quite under 7",
        "orders with no total amount over 7",
    ],
)
def test_a_negation_a_word_or_two_before_is_unclear_and_unpaired(question: str) -> None:
    (value,) = extract_values(question, shop_graph())
    assert value.comparison is None
    assert has_unclear_negation(question, value)


def test_has_unclear_negation_is_false_without_a_negation_or_a_bare_word() -> None:
    for question in ("total amount over 7", "total amount not 7", "total amount 7"):
        (value,) = extract_values(question, shop_graph())
        assert not has_unclear_negation(question, value), question


def test_plain_comparisons_writes_the_hint_words() -> None:
    for question, plain in (
        ("orders with total amount under 7", "orders with total amount less than 7"),
        ("orders with total amount over $7", "orders with total amount more than $7"),
        ("total amount isn't over 7", "total amount at most 7"),
        ("total amount never below 7", "total amount at least 7"),
    ):
        values = extract_values(question, shop_graph())
        assert plain_comparisons(question, values) == plain


def test_plain_comparisons_leaves_other_words_alone() -> None:
    for question in (
        "total amount more than 7",
        "employees under manager 2",
        "orders over March 2024",
        "total amount not much over 7",
    ):
        values = extract_values(question, shop_graph())
        assert plain_comparisons(question, values) == question


def test_plain_question_reports_an_unclear_negation() -> None:
    assert plain_question("total amount under 7", shop_graph()) == (
        "total amount less than 7",
        False,
    )
    unclear = "total amount not much over 7"
    assert plain_question(unclear, shop_graph()) == (unclear, True)


def test_plain_question_rejects_bad_input() -> None:
    with pytest.raises(OperatorError, match="question must be a string"):
        plain_question(3, shop_graph())  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        plain_question("total amount under 7", "shop")  # type: ignore[arg-type]
