"""ANT-107 end to end on joins_shop, with the real model.

A refused question carries 3 hints (closest versions with trails, no SQL)
and a reason naming the cause that refused it; the Fallback is called
only then. Never skipped: start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import (
    ANSWERED,
    ANSWERED_BY_FALLBACK,
    CANNOT_ANSWER,
    Answer,
)
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_fallback import Answering
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant107")
    return prepare_schema(
        joins_shop_schema,
        "joins_shop",
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=Caps(3, 2, 1, 1, MAX_CANDIDATES),
        encoder=MiniLMEncoder(),
    )


def assert_refused_with_hints(result: Answer, question: str) -> None:
    """Assert cannot_answer, no SQL, 3 hints with trails and a reason."""
    assert result.status == CANNOT_ANSWER, question
    assert result.chosen is None, question
    assert len(result.hints) == 3, question
    assert all(hint.trail.final.sentence == hint.sentence for hint in result.hints)
    assert result.reason.endswith("; closest: " + result.hints[0].sentence), question


@pytest.mark.parametrize("question", ["what is the weather", "who won the world cup"])
def test_an_off_topic_question_is_below_the_threshold(
    prepared: PreparedSchema, question: str
) -> None:
    result = answer(prepared, question)
    assert_refused_with_hints(result, question)
    assert result.best_score is not None and result.best_score < 0.3
    assert result.reason.startswith("no candidate above 0.3 (best ")


@pytest.mark.parametrize(
    ("question", "start"),
    [
        ("7 orders", 'the closest version leaves the number "7" unused'),
        ("orders not after January 2026", "the question has a negation"),
        (
            "orders whose total amount is not more than 7",
            "the closest version meets the negated comparison with EXISTS",
        ),
    ],
)
def test_a_refusal_above_the_threshold_names_its_real_cause(
    prepared: PreparedSchema, question: str, start: str
) -> None:
    result = answer(prepared, question)
    assert_refused_with_hints(result, question)
    assert result.best_score is not None and result.best_score >= 0.3
    assert result.reason.startswith(start), result.reason


def test_latest_2_orders_per_customer_gives_the_hand_written_rows(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    """It used to be refused ("per customer" unused); ANT-128 brings the
    top-N candidate in from below the top-k. Moved out of the refusal test
    above with the user's approval (2026-12-25)."""
    result = answer(prepared, "latest 2 orders per customer")
    assert result.status == ANSWERED and result.hints == ()
    query = result.chosen.query
    index = result.chosen.version.candidate.output_columns.index("orders.id")
    with open_connection(joins_shop_schema) as connection:
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    assert sorted(row[index] for row in rows) == [10, 11, 12]


def test_a_fallback_answers_a_refused_question(prepared: PreparedSchema) -> None:
    answering = Answering()
    result = answer(prepared, "what is the weather", fallback=answering)
    assert result.status == ANSWERED_BY_FALLBACK and result.from_fallback
    assert len(answering.calls) == 1 and answering.calls[0][2] == result.hints


@pytest.mark.parametrize(
    "question",
    ["orders with total amount under 7", "latest 5 orders", "empty orders"],
)
def test_an_answered_question_has_no_hints_and_never_calls_the_fallback(
    prepared: PreparedSchema, question: str
) -> None:
    answering = Answering()
    result = answer(prepared, question, fallback=answering)
    assert result.status == ANSWERED, question
    assert answering.calls == [] and result.hints == () and result.reason == ""
