"""ANT-126: a version that leaves a number of the question unused does not
answer it (covers_values, covers_question)."""

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.answer import (
    AnswerError,
    ScoredVersion,
    choose_version,
    covers_question,
    covers_values,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.test_where import shop_graph
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_answer_coverage import with_steps
from brutal_sql.runtime.test_pipeline import ORDERS, expand

SEVEN = "7 orders"
OVER_7 = "orders with total amount more than 7"


def values_of(question: str) -> list:
    """Return the values of the question on the shop graph."""
    return extract_values(question, shop_graph())


def test_a_number_used_by_a_where_step_is_covered() -> None:
    step = Step("where", (MatchedWords("more than 7", 25, 36),))
    assert covers_values(with_steps(step), values_of(OVER_7))


def test_a_number_no_step_used_is_not_covered() -> None:
    assert not covers_values(with_steps(), values_of(SEVEN))
    other = Step("order_limit", (MatchedWords("orders", 2, 8),))
    assert not covers_values(with_steps(other), values_of(SEVEN))


def test_no_numbers_are_always_covered() -> None:
    assert covers_values(with_steps(), [])
    assert covers_values(with_steps(), values_of("orders in January 2026"))
    assert covers_values(with_steps(), values_of("pending orders"))


def test_every_number_must_be_used() -> None:
    question = "orders with total amount between 3 and 9"
    values = values_of(question)
    assert len(values) == 2
    first_only = Step("where", (values[0].words,))
    assert not covers_values(with_steps(first_only), values)
    both = Step("where", (values[0].words, values[1].words))
    assert covers_values(with_steps(both), values)


def test_the_pipeline_where_step_covers_its_number() -> None:
    versions = {v.operators: v for v in expand(OVER_7, ORDERS)}
    values = values_of(OVER_7)
    assert covers_values(versions[("where",)], values)
    assert not covers_values(versions[()], values)


@pytest.mark.parametrize("version", [None, ORDERS, "version"])
def test_covers_values_refuses_what_is_not_a_version(version: object) -> None:
    with pytest.raises(AnswerError, match="Version"):
        covers_values(version, [])  # type: ignore[arg-type]


@pytest.mark.parametrize("values", ["7", [7], None])
def test_covers_values_refuses_what_is_not_values(values: object) -> None:
    with pytest.raises(AnswerError, match="values"):
        covers_values(with_steps(), values)  # type: ignore[arg-type]


def chosen(version: Version):
    """Return the ChosenVersion of a single runnable version."""
    return choose_version([ScoredVersion(version, 0.5)])


def test_covers_question_needs_both_the_hints_and_the_numbers() -> None:
    versions = {v.operators: v for v in expand(OVER_7, ORDERS)}
    hints, values = read_hints(OVER_7), values_of(OVER_7)
    assert covers_question(chosen(versions[("where",)]), hints, values)
    assert not covers_question(chosen(versions[()]), hints, values)
    assert not covers_question(chosen(versions[()]), [], values)


def test_covers_question_of_no_chosen_version_is_false() -> None:
    assert not covers_question(None, [], [])


def test_covers_question_refuses_what_is_not_a_chosen_version() -> None:
    with pytest.raises(AnswerError, match="ChosenVersion"):
        covers_question(with_steps(), [], [])  # type: ignore[arg-type]
