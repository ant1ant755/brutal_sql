"""Unit tests for the min_score threshold of answer and answer_question (ANT-75).

No database or model: answer runs on the in-memory PreparedSchema of the
ANT-74 tests with the fake encoder. Its 8-number vectors are hash noise, so
the boundary is read from a real run (the best score of a question) instead
of being written down.
"""

import inspect
import logging
import math
from pathlib import Path

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import (
    ANSWERED,
    CANNOT_ANSWER,
    Answer,
    answer,
    answer_question,
)
from brutal_sql.flow.test_answer_question import NOWHERE, PREPARED
from brutal_sql.scoring import DEFAULT_MIN_SCORE
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.scoring.test_index import CANDIDATES

UNRELATED = "what is the weather today"
BAD_MIN_SCORES = [-0.1, 1.5, math.nan, True, None, "0.3"]


def best_score_of(question: str) -> float:
    """The best fake score of question, with no threshold in the way."""
    score = answer(PREPARED, question, 3, min_score=0.0).matches[0].score
    assert 0.0 < score < 1.0, f"fake best score {score} leaves no room around it"
    return score


def test_best_score_below_min_score_cannot_answer_but_keeps_the_matches() -> None:
    min_score = math.nextafter(best_score_of(UNRELATED), 2.0)
    result = answer(PREPARED, UNRELATED, 3, min_score=min_score)
    assert result.status == CANNOT_ANSWER
    assert len(result.matches) == 3
    assert result.matches == answer(PREPARED, UNRELATED, 3, min_score=0.0).matches


def test_far_below_min_score_cannot_answer() -> None:
    result = answer(PREPARED, UNRELATED, 3, min_score=0.99)
    assert result.status == CANNOT_ANSWER
    assert result.best_score == pytest.approx(best_score_of(UNRELATED))


def test_best_score_equal_to_min_score_is_answered() -> None:
    best = best_score_of(UNRELATED)
    result = answer(PREPARED, UNRELATED, 3, min_score=best)
    assert result.status == ANSWERED
    assert result.best_score == best


def test_best_score_above_the_default_min_score_is_answered() -> None:
    result = answer(PREPARED, CANDIDATES[3].sentence, 3)
    assert result.status == ANSWERED
    assert result.best_score == pytest.approx(1.0, abs=1e-6)
    assert result.best_score >= DEFAULT_MIN_SCORE


def test_min_score_zero_always_answers() -> None:
    assert answer(PREPARED, UNRELATED, min_score=0).status == ANSWERED


@pytest.mark.parametrize("function", [answer, answer_question])
def test_min_score_defaults_to_default_min_score(function: object) -> None:
    parameter = inspect.signature(function).parameters["min_score"]  # type: ignore
    assert parameter.default == DEFAULT_MIN_SCORE
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY


def test_no_matches_have_no_best_score() -> None:
    assert Answer(CANNOT_ANSWER, []).best_score is None


def test_best_score_is_logged_for_every_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    best = best_score_of(UNRELATED)
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.answer_question"):
        answer(PREPARED, UNRELATED, 3, min_score=0.99)
    assert f"best score {best:.4f}" in caplog.text
    assert "min_score 0.99" in caplog.text
    assert f"status {CANNOT_ANSWER}" in caplog.text


@pytest.mark.parametrize("min_score", BAD_MIN_SCORES)
def test_answer_refuses_min_score_outside_0_to_1(min_score: object) -> None:
    with pytest.raises(ProcessingError, match="min_score must be a number from 0"):
        answer(PREPARED, UNRELATED, min_score=min_score)  # type: ignore[arg-type]


@pytest.mark.parametrize("min_score", BAD_MIN_SCORES)
def test_answer_question_refuses_min_score_before_any_database_work(
    min_score: object,
) -> None:
    with pytest.raises(ProcessingError, match="min_score must be a number from 0"):
        answer_question(
            NOWHERE,
            "shop",
            UNRELATED,
            annotations_file=Path("missing.json"),
            work_folder=Path("."),
            encoder=FakeEncoder(),
            min_score=min_score,  # type: ignore[arg-type]
        )
