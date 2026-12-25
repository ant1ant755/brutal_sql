"""ANT-126: a version that leaves a number of the question unused does not
answer it (covers_values, covers_question)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.answer import (
    AnswerError,
    ScoredVersion,
    choose_version,
    covers_question,
    covers_values,
    negation_meets_exists,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.test_where import shop_graph
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_answer_coverage import with_steps
from brutal_sql.runtime.test_pipeline import ORDERS, expand
from brutal_sql.scoring.retrieve import Match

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


ORDERS_SQL = 'SELECT "orders"."id"\nFROM "shop"."orders" AS "orders"'


def exists_version(sql_tail: str) -> Version:
    """Return a version with no steps over an orders candidate ending in sql_tail."""
    candidate = Candidate(
        candidate_id="orders/v1/r:orders",
        sentence="orders.",
        sql_template=ORDERS_SQL + sql_tail,
        slots=(),
        tree_key="orders[]",
        shape_id="",
        output_columns=("orders.id",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


SEMI = exists_version(
    '\nWHERE EXISTS (SELECT 1 FROM "shop"."order_items" AS "order_items" '
    'WHERE "order_items"."order_id" = "orders"."id")'
)
ANTI = exists_version(
    '\nWHERE NOT EXISTS (SELECT 1 FROM "shop"."complaints" AS "complaints" '
    'WHERE "complaints"."order_id" = "orders"."id")'
)
PLAIN = exists_version("")


@pytest.mark.parametrize(
    "question",
    [
        "orders whose total amount is not more than 7",
        "orders with total amount no less than 7",
        "orders with no complaints and total amount no more than 7",
    ],
)
def test_a_negated_comparison_meeting_exists_is_refused(question: str) -> None:
    hints = read_hints(question)
    assert negation_meets_exists(SEMI, hints)
    assert negation_meets_exists(ANTI, hints)
    assert not covers_question(chosen(SEMI), hints, [])


@pytest.mark.parametrize(
    ("version", "question"),
    [
        (PLAIN, "orders whose total amount is not more than 7"),
        (SEMI, "orders with total amount at most 7"),
        (ANTI, "orders with no complaints and total amount more than 7"),
        (SEMI, "orders with order items"),
    ],
)
def test_no_negated_comparison_or_no_exists_is_not_refused(
    version: Version, question: str
) -> None:
    assert not negation_meets_exists(version, read_hints(question))


def test_negation_meets_exists_refuses_bad_input() -> None:
    with pytest.raises(AnswerError, match="Version"):
        negation_meets_exists(None, [])  # type: ignore[arg-type]
    with pytest.raises(AnswerError, match="hints"):
        negation_meets_exists(PLAIN, ["no more than"])  # type: ignore[list-item]
